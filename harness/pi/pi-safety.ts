import { execFile } from "node:child_process";
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";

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
	function evaluate(event: string, call: Tool, cwd: string): Promise<Result> {
		const payload = JSON.stringify({ event, tool: call.toolName, input: call.input, cwd });
		return new Promise<Result>((resolve, reject) => {
			const child = execFile(python, ["-E", "-s", policy], { cwd, timeout: 25_000 }, (error, stdout) => {
				if (error) return reject(error);
				try {
					const parsed: unknown = JSON.parse(stdout);
					if (isValidResult(event, parsed)) {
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

	async function before(call: Tool, cwd: string) {
		if (!GUARDED_TOOL.test(call.toolName)) return;
		const res = await evaluate("pre_tool", call, cwd);
		if (res.decision === "deny") return { block: true, reason: res.reason };
	}

	async function after<T extends Tool & { content: Array<{ type: string }> }>(call: T, cwd: string) {
		if (call.toolName !== "edit" && call.toolName !== "write") return;
		const res = await evaluate("post_edit", call, cwd);
		if (res.decision === "allow") return;
		const text = res.decision === "deny" ? res.reason : res.message;
		return { ...call, content: [...call.content, { type: "text" as const, text }] };
	}

	function register(pi: ExtensionAPI) {
		pi.on("tool_call", (e, ctx) => before(e, ctx.cwd));
		pi.on("tool_result", (e, ctx) => after(e, ctx.cwd));
	}

	return { before, after, register };
}
