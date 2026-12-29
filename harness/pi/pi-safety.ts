import { execFile } from "node:child_process";
import type { ExtensionAPI, InputEvent } from "@earendil-works/pi-coding-agent";

type PolicyEvent =
	| { event: "user_prompt"; session_id: string; source: "user"; input: { text: string } }
	| { event: "pre_tool"; session_id: string | undefined; tool: string; input: unknown }
	| { event: "post_edit"; tool: string; input: unknown };

type Result =
	| { decision: "allow" }
	| { decision: "deny"; reason: string }
	| { decision: "diagnostic"; message: string };
type Tool = { toolName: string; input: unknown };

const GUARDED_TOOL = /^(?:bash|.+__(?:merge_pull_request|ctx_(?:execute(?:_file)?|batch(?:_execute)?)))$/;

function isValidResult(event: string, value: unknown): value is Result {
	if (!value || typeof value !== "object") return false;
	const res = value as Record<string, unknown>;
	if (res.decision === "allow") return true;
	if (res.decision === "deny" && typeof res.reason === "string") return true;
	return event === "post_edit" && res.decision === "diagnostic" && typeof res.message === "string";
}

export function safetyHooks(python: string, policy: string) {
	function evaluate(request: PolicyEvent, cwd: string): Promise<Result> {
		const payload = JSON.stringify({ ...request, cwd });
		return new Promise<Result>((resolve, reject) => {
			const child = execFile(python, ["-E", "-s", policy, "--host", "pi"], { cwd, timeout: 25_000 }, (error, stdout) => {
				if (error) return reject(error);
				try {
					const parsed: unknown = JSON.parse(stdout);
					if (isValidResult(request.event, parsed)) {
						return resolve(parsed);
					}
					reject(new Error("Invalid safety policy decision"));
				} catch (err) {
					reject(err);
				}
			});
			child.stdin?.on("error", reject).end(payload);
		}).catch((err: Error): Result => ({ decision: "deny", reason: `Safety check failed. ${err.message}` }));
	}

	async function input(e: InputEvent, cwd: string, sessionId: string) {
		// Pi identifies interactive input, but earlier extensions can still transform it.
		if (e.source !== "interactive" || typeof e.text !== "string" || !e.text || !sessionId?.trim()) return;
		if (e.images !== undefined && (!Array.isArray(e.images) || e.images.length !== 0)) return;
		if (Object.keys(e).some(key => !["type", "text", "source", "images", "streamingBehavior"].includes(key))) return;
		const res = await evaluate({ event: "user_prompt", session_id: sessionId, source: "user", input: { text: e.text } }, cwd);
		if (res.decision === "deny") throw new Error(res.reason);
	}

	async function before(call: Tool, cwd: string, sessionId?: string) {
		if (!GUARDED_TOOL.test(call.toolName)) return;
		const res = await evaluate({ event: "pre_tool", tool: call.toolName, input: call.input, session_id: sessionId }, cwd);
		if (res.decision === "deny") return { block: true, reason: res.reason };
	}

	async function after<T extends Tool & { content: Array<{ type: string }> }>(call: T, cwd: string) {
		if (call.toolName !== "edit" && call.toolName !== "write") return;
		const res = await evaluate({ event: "post_edit", tool: call.toolName, input: call.input }, cwd);
		if (res.decision === "allow") return;
		const text = res.decision === "deny" ? res.reason : res.message;
		return { ...call, content: [...call.content, { type: "text" as const, text }] };
	}

	function register(pi: ExtensionAPI) {
		pi.on("input", (e, ctx) => input(e, ctx.cwd, ctx.sessionManager.getSessionId()));
		pi.on("tool_call", (e, ctx) => before(e, ctx.cwd, ctx.sessionManager.getSessionId()));
		pi.on("tool_result", (e, ctx) => after(e, ctx.cwd));
	}

	return { input, before, after, register };
}
