import { execFile } from "node:child_process";
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";

type Result = { decision: "allow" } | { decision: "deny"; reason: string } | { decision: "diagnostic"; message: string };
type Tool = { toolName: string; input: unknown };
const guarded = /^(?:bash|.+__(?:merge_pull_request|ctx_(?:execute(?:_file)?|batch(?:_execute)?)))$/;

export function safetyHooks(python: string, policy: string) {
	function evaluate(event: string, call: Tool, cwd: string): Promise<Result> {
		const payload = JSON.stringify({ event, tool: call.toolName, input: call.input, cwd });
		return new Promise<Result>((resolve, reject) => {
			const child = execFile(python, ["-E", "-s", policy], { cwd, timeout: 25_000 }, (error, stdout) => {
				if (error) return reject(error);
				try {
					const r = JSON.parse(stdout);
					if (r.decision === "allow" || (r.decision === "deny" && typeof r.reason === "string") ||
						(event === "post_edit" && r.decision === "diagnostic" && typeof r.message === "string")) {
						return resolve(r);
					}
					reject(new Error("Invalid safety policy decision"));
				} catch (e) { reject(e); }
			});
			child.stdin?.on("error", reject).end(payload);
		}).catch((e): Result => ({ decision: "deny", reason: `Safety check failed. ${e.message}` }));
	}

	async function before(call: Tool, cwd: string) {
		if (!guarded.test(call.toolName)) return;
		const r = await evaluate("pre_tool", call, cwd);
		if (r.decision === "deny") return { block: true, reason: r.reason };
	}

	async function after<T extends Tool & { content: Array<{ type: string }> }>(call: T, cwd: string) {
		if (call.toolName !== "edit" && call.toolName !== "write") return;
		const r = await evaluate("post_edit", call, cwd);
		if (r.decision === "allow") return;
		return { ...call, content: [...call.content, { type: "text" as const, text: r.decision === "deny" ? r.reason : r.message }] };
	}

	function register(pi: ExtensionAPI) {
		pi.on("tool_call", (e, ctx) => before(e, ctx.cwd));
		pi.on("tool_result", (e, ctx) => after(e, ctx.cwd));
	}
	return { before, after, register };
}
