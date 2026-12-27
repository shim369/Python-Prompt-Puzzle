// A stand-in for an OpenAI-compatible LLM (served to the API as "ollama"), so E2E runs
// score real answers without any external service.
//
// - A prompt mentioning "upper" gets the input in capitals; any other prompt gets the input
//   back unchanged.
// - A prompt containing "simulate-outage" gets a 503, so the gateway switches to demo mode.
// - Every answer waits FAKE_LLM_DELAY_MS (default 0), which load tests use.
// - Grader requests (those with response_format) always pass.
import { createServer } from "node:http";
import process from "node:process";
import { setTimeout } from "node:timers";

const port = Number(process.env.FAKE_LLM_PORT ?? 18081);
const delayMs = Number(process.env.FAKE_LLM_DELAY_MS ?? 0);

function reply(content) {
  return {
    id: "chatcmpl-fake",
    object: "chat.completion",
    created: Math.floor(Date.now() / 1000),
    model: "fake",
    choices: [{ index: 0, message: { role: "assistant", content }, finish_reason: "stop" }],
    usage: { prompt_tokens: 20, completion_tokens: 10, total_tokens: 30 },
  };
}

function answer(request) {
  if (request.response_format) return JSON.stringify({ pass: true, reason: "Looks right." });
  const text = request.messages.at(-1)?.content ?? "";
  const [prompt, ...rest] = text.split("\n\n");
  const input = rest.join("\n\n");
  return /upper/i.test(prompt) ? input.toUpperCase() : input;
}

createServer((req, res) => {
  if (req.method === "GET" && req.url === "/health") {
    res.writeHead(200).end("ok");
    return;
  }
  if (req.method !== "POST" || !req.url?.endsWith("/chat/completions")) {
    res.writeHead(404).end();
    return;
  }
  let body = "";
  req.on("data", (chunk) => (body += chunk));
  req.on("end", () => {
    const request = JSON.parse(body);
    const status = body.includes("simulate-outage") ? 503 : 200;
    const payload = status === 200 ? reply(answer(request)) : { error: { message: "down" } };
    setTimeout(() => {
      res.writeHead(status, { "content-type": "application/json" }).end(JSON.stringify(payload));
    }, delayMs);
  });
}).listen(port, "127.0.0.1");
