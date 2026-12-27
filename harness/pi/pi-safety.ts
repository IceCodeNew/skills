import { execFile } from "node:child_process";
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";

type Result = { decision: "allow" } | { decision: "deny"; reason: string } | { decision: "diagnostic"; message: string };
type Tool = { toolName: string; input: unknown };
const guarded = /^(?:bash|.+__(?:merge_pull_request|ctx_(?:execute(?:_file)?|batch(?:_execute)?)))$/;

export function safetyHooks(python: string, policy: string) {
	const run = (event: string, call: Tool, cwd: string): Promise<Result> =>
		new Promise<Result>((resolve, reject) => {
			const child = execFile(python, ["-E", "-s", policy], { cwd, timeout: 25_000 }, (err, out) => {
				if (err) return reject(err);
				try {
					const r = JSON.parse(out);
					if (r.decision === "allow" || (r.decision === "deny" && typeof r.reason === "string") || (event === "post_edit" && r.decision === "diagnostic" && typeof r.message === "string")) return resolve(r);
					reject(new Error("Invalid safety policy decision"));
				} catch (e) { reject(e); }
			});
			child.stdin?.on("error", reject).end(JSON.stringify({ event, tool: call.toolName, input: call.input, cwd }));
		}).catch((e): Result => ({ decision: "deny", reason: `Safety check failed. ${e.message}` }));
	const before = async (call: Tool, cwd: string) => {
		if (!guarded.test(call.toolName)) return;
		const r = await run("pre_tool", call, cwd);
		if (r.decision === "deny") return { block: true, reason: r.reason };
	};
	const after = async <T extends Tool & { content: Array<{ type: string }> }>(call: T, cwd: string) => {
		if (call.toolName !== "edit" && call.toolName !== "write") return;
		const r = await run("post_edit", call, cwd);
		return r.decision === "allow" ? undefined : { ...call, content: [...call.content, { type: "text" as const, text: r.decision === "deny" ? r.reason : r.message }] };
	};
	return { before, after, register: (pi: ExtensionAPI) => { pi.on("tool_call", (e, ctx) => before(e, ctx.cwd)); pi.on("tool_result", (e, ctx) => after(e, ctx.cwd)); } };
}
