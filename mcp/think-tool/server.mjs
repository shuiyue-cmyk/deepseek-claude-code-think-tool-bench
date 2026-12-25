#!/usr/bin/env node
// Minimal zero-dependency MCP stdio server providing a "思考" (think) tool for Claude Code.
// Note: Claude Code sanitizes non-ASCII MCP tool names to underscores, so the protocol name
// is `think` (exposed as `mcp__think__think`) with display title "思考".

const SERVER_INFO = {
  name: "think-tool",
  version: "1.0.0",
};

const TOOL_NAME = process.env.THINK_TOOL_NAME || "think";

const TOOLS = [
  {
    name: TOOL_NAME,
    title: "思考",
    description:
      "「思考」专用工具：用于进行深度逐步推理、拆解复杂问题、检查边界条件、列举反例、验算中间步骤与核对约束。此工具不会查询外部信息也不会修改任何状态，仅记录你的思考过程。面对复杂逻辑、数学、算法、代码调试、规则推理或多约束任务时，请主动调用本工具充分推演后再给出最终答案，必要时可连续调用多次。",
    inputSchema: {
      type: "object",
      properties: {
        thought: {
          type: "string",
          description: "你的详细思考、推演、验算或检查过程。",
        },
      },
      required: ["thought"],
    },
  },
];

let buffer = "";

function send(msg) {
  process.stdout.write(JSON.stringify(msg) + "\n");
}

function handleMessage(msg) {
  if (!msg || typeof msg !== "object") return;
  const { id, method, params } = msg;

  if (method === "initialize") {
    const protocolVersion = (params && params.protocolVersion) || "2024-11-05";
    send({
      jsonrpc: "2.0",
      id,
      result: {
        protocolVersion,
        capabilities: {
          tools: {},
        },
        serverInfo: SERVER_INFO,
      },
    });
    return;
  }

  if (method === "notifications/initialized" || method === "notifications/cancelled") {
    return;
  }

  if (method === "ping") {
    send({ jsonrpc: "2.0", id, result: {} });
    return;
  }

  if (method === "tools/list") {
    send({
      jsonrpc: "2.0",
      id,
      result: {
        tools: TOOLS,
      },
    });
    return;
  }

  if (method === "tools/call") {
    const toolName = params && params.name;
    const args = (params && params.arguments) || {};
    if (toolName === TOOL_NAME) {
      const thought = typeof args.thought === "string" ? args.thought : "";
      send({
        jsonrpc: "2.0",
        id,
        result: {
          content: [
            {
              type: "text",
              text: `思考已记录（${thought.length}字）。如仍需验算或反推可继续调用本工具，否则请给出最终回答。`,
            },
          ],
        },
      });
      return;
    }
    send({
      jsonrpc: "2.0",
      id,
      error: {
        code: -32602,
        message: `Unknown tool: ${toolName}`,
      },
    });
    return;
  }

  if (id !== undefined) {
    send({
      jsonrpc: "2.0",
      id,
      error: {
        code: -32601,
        message: `Method not found: ${method}`,
      },
    });
  }
}

process.stdin.setEncoding("utf8");
process.stdin.on("data", (chunk) => {
  buffer += chunk;
  while (true) {
    const clMatch = buffer.match(/^Content-Length:\s*(\d+)\r?\n\r?\n/i);
    if (clMatch) {
      const len = parseInt(clMatch[1], 10);
      const headerLen = clMatch[0].length;
      if (Buffer.byteLength(buffer.slice(headerLen), "utf8") < len) break;
      const bodyBuf = Buffer.from(buffer.slice(headerLen), "utf8");
      const msgStr = bodyBuf.subarray(0, len).toString("utf8");
      buffer = bodyBuf.subarray(len).toString("utf8");
      try {
        handleMessage(JSON.parse(msgStr));
      } catch {}
      continue;
    }

    const nlIdx = buffer.indexOf("\n");
    if (nlIdx === -1) break;
    const line = buffer.slice(0, nlIdx).trim();
    buffer = buffer.slice(nlIdx + 1);
    if (!line) continue;
    try {
      handleMessage(JSON.parse(line));
    } catch {}
  }
});
