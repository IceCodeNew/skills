import { addDiagnosticResult } from "../scripts/pi-safety.ts";

const structuredContent = { machine: { status: "ok" } };
const details = { exitCode: 0 };
const usage = { input: 1, output: 2 };
const original = {
	content: [{ type: "text", text: "tool output" }],
	structuredContent,
	details,
	isError: false,
	usage,
};
const result = addDiagnosticResult(original, "diagnostic");

if (result.content.length !== 2 || result.content[1].text !== "diagnostic") {
	throw new Error("diagnostic was not appended to tool content");
}
if (
	result.structuredContent !== structuredContent ||
	result.details !== details ||
	result.isError !== false ||
	result.usage !== usage
) {
	throw new Error("tool result fields were not preserved");
}

console.log("Pi tool result fields preserved");
