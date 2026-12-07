// CopilotKit runtime: forwards each chat turn to the Python agent (api/server.py at /chat)
// over AG-UI. Runs strictly on the Next.js server, never in the browser.
import { CopilotRuntime, InMemoryAgentRunner, createCopilotEndpointSingleRoute } from "@copilotkit/runtime/v2";
import { CrewAIAgent } from "@ag-ui/crewai";
import { handle } from "hono/vercel";

const backendBase = (process.env.BACKEND_API_URL || "http://127.0.0.1:8000").replace(/\/$/, "");
const agentUrl = process.env.STOCK_AGENT_URL ?? `${backendBase}/chat`;

const runtime = new CopilotRuntime({
  agents: {
    stock_chat: new CrewAIAgent({ url: agentUrl }),
  },
  runner: new InMemoryAgentRunner(),
});

const app = createCopilotEndpointSingleRoute({ runtime, basePath: "/api/copilotkit" });

const handler = handle(app);
export const GET = handler;
export const POST = handler;
