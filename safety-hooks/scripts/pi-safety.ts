import { spawn } from "node:child_process";
import { fileURLToPath } from "node:url";
import type { ExtensionAPI, ExtensionContext } from "@earendil-works/pi-coding-agent";

const PYTHON = process.env.CLAUDE_HOOK_PYTHON || process.env.PYTHON || "python3";
const POLICY = fileURLToPath(new URL("./policy-cli.py", import.meta.url));
const POLICY_TIMEOUT_MS = 25_000;

type PolicyResult =
	| { decision: "allow" }
	| { decision: "deny"; reason: string }
	| { decision: "diagnostic"; message: string };

function sessionCwd(ctx: ExtensionContext): string {
	try {
		const cwd = ctx?.sessionManager?.getCwd?.();
		return typeof cwd === "string" ? cwd : "";
	} catch {
		return "";
	}
}

function evaluate(event: Record<string, unknown>, cwd: string): Promise<PolicyResult> {
	return new Promise((resolve) => {
		const child = spawn(PYTHON, ["-E", "-s", POLICY], {
			cwd: cwd || undefined,
			stdio: ["pipe", "pipe", "pipe"],
		});
		let stdout = "";
		let stderr = "";
		let finished = false;
		const timer = setTimeout(() => {
			if (finished) return;
			finished = true;
			child.kill("SIGKILL");
			resolve({
				decision: "deny",
				reason: "Portable safety policy timed out before making a decision",
			});
		}, POLICY_TIMEOUT_MS);

		child.stdout.on("data", (chunk) => {
			stdout += chunk.toString();
		});
		child.stderr.on("data", (chunk) => {
			stderr += chunk.toString();
		});
		child.on("error", (error) => {
			if (finished) return;
			finished = true;
			clearTimeout(timer);
			resolve({
				decision: "deny",
				reason: `Portable safety policy could not start: ${error.message}`,
			});
		});
		child.on("close", (code) => {
			if (finished) return;
			finished = true;
			clearTimeout(timer);
			if (code !== 0) {
				resolve({
					decision: "deny",
					reason: `Portable safety policy exited ${code}: ${stderr.trim()}`,
				});
				return;
			}
			try {
				const result = JSON.parse(stdout) as PolicyResult;
				if (
					result.decision === "allow" ||
					(result.decision === "deny" && typeof result.reason === "string") ||
					(result.decision === "diagnostic" && typeof result.message === "string")
				) {
					resolve(result);
					return;
				}
			} catch {
				// Fall through to the fail-closed result below.
			}
			resolve({
				decision: "deny",
				reason: "Portable safety policy returned an invalid decision",
			});
		});
		child.stdin.end(JSON.stringify(event));
	});
}

function addDiagnostic(
	content: Array<{ type: string; [key: string]: unknown }>,
	text: string,
): Array<{ type: string; [key: string]: unknown }> {
	return [...content, { type: "text", text }];
}

export function addDiagnosticResult<
	T extends { content: Array<{ type: string; [key: string]: unknown }> },
>(event: T, text: string): T {
	return { ...event, content: addDiagnostic(event.content, text) };
}

export default function (pi: ExtensionAPI) {
	pi.on("tool_call", async (event, ctx) => {
		if (event.toolName !== "bash") return undefined;
		const cwd = sessionCwd(ctx);
		const result = await evaluate(
			{
				event: "pre_tool",
				tool: "bash",
				input: event.input,
				cwd,
			},
			cwd,
		);
		if (result.decision === "deny") {
			return { block: true, reason: result.reason };
		}
		return undefined;
	});

	pi.on("tool_result", async (event, ctx) => {
		if (event.toolName !== "edit" && event.toolName !== "write") return undefined;
		const cwd = sessionCwd(ctx);
		const result = await evaluate(
			{
				event: "post_edit",
				tool: event.toolName,
				input: event.input,
				cwd,
			},
			cwd,
		);
		if (result.decision === "allow") return undefined;
		const message =
			result.decision === "diagnostic"
				? `Post-edit diagnostic:\n${result.message}`
				: `Post-edit policy error:\n${result.reason}`;
		return addDiagnosticResult(event, message);
	});
}
