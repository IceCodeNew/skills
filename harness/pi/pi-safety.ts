import { execFile } from "node:child_process";
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";

type Result =
	| { decision: "allow" }
	| { decision: "deny"; reason: string }
	| { decision: "diagnostic"; message: string };

type Tool = { toolName: string; input: unknown };
const guarded = /^(?:bash|.+__(?:merge_pull_request|ctx_(?:execute(?:_file)?|batch(?:_execute)?)))$/;

export function safetyHooks(python: string, policy: string) {
	function evaluate(event: string, call: Tool, cwd: string): Promise<Result> {
		const payload = JSON.stringify({ event, tool: call.toolName, input: call.input, cwd });
		return new Promise<Result>((resolve, reject) => {
			const child = execFile(python, ["-E", "-s", policy], { cwd, timeout: 25_000 }, (error, stdout) => {
				if (error) return reject(error);
				try {
					const result = JSON.parse(stdout);
					if (result.decision === "allow" ||
						(result.decision === "deny" && typeof result.reason === "string") ||
						(event === "post_edit" && result.decision === "diagnostic" && typeof result.message === "string")) {
						return resolve(result);
					}
					reject(new Error("Invalid safety policy decision"));
				} catch (error) {
					reject(error);
				}
			});
			child.stdin?.on("error", reject).end(payload);
		}).catch((error): Result => ({ decision: "deny", reason: `Safety check failed. ${error.message}` }));
	}

	async function before(call: Tool, cwd: string) {
		if (!guarded.test(call.toolName)) return;
		const result = await evaluate("pre_tool", call, cwd);
		if (result.decision === "deny") return { block: true, reason: result.reason };
	}

	async function after<T extends Tool & { content: Array<{ type: string }> }>(call: T, cwd: string) {
		if (call.toolName !== "edit" && call.toolName !== "write") return;
		const result = await evaluate("post_edit", call, cwd);
		if (result.decision === "allow") return;
		const text = result.decision === "deny" ? result.reason : result.message;
		return { ...call, content: [...call.content, { type: "text" as const, text }] };
	}

	function register(pi: ExtensionAPI) {
		pi.on("tool_call", (event, ctx) => before(event, ctx.cwd));
		pi.on("tool_result", (event, ctx) => after(event, ctx.cwd));
	}
	return { before, after, register };
}
