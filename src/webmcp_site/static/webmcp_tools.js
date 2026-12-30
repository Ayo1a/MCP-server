/*
 * Step 3 of docs/research/webmcp_plan.md.
 *
 * Every reference to document.modelContext in this site lives in this one
 * file, because the WebMCP API is still a draft and changing. If the API
 * is not present (older Chrome, the feature flag off, or any other
 * browser), registerExposedTools() returns immediately and every normal
 * page feature (login, logout, links) keeps working untouched - WebMCP is
 * additive, never required.
 *
 * The tool list and each tool's inputSchema come only from GET /api/tools,
 * which the server builds from config/settings.json + exposed_tools.json
 * read-only on the server side - no endpoint URL, API key, or other
 * internal detail is ever present in this file or in what it fetches.
 */
(function () {
  "use strict";

  // Test-observable completion flags only (no secrets, no internal URLs) -
  // let an automated test know registration has finished, since it is
  // async and runs immediately on page load.
  window.__webmcpReady = false;
  window.__webmcpRegisterError = null;

  async function callTool(name, input) {
    const response = await fetch("/api/tools/call", {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name: name, input: input || {} }),
    });
    const body = await response.json();
    if (!response.ok) {
      // Resolves with a structured {error: message}, instead of throwing -
      // confirmed by hand (see webmcp_knowledge.md): Chrome's executeTool()
      // wraps ANY rejection from this function into the same generic
      // "OperationError: Tool execution failed", hiding the real reason
      // from the caller. Returning the reason as data (mirroring how an
      // MCP tool reports an error as text, not as a transport-level
      // exception) is the only way the real message reaches the caller.
      return { error: body.error || ("tool call failed with status " + response.status) };
    }
    return body.result;
  }

  async function registerExposedTools() {
    try {
      if (!document.modelContext || typeof document.modelContext.registerTool !== "function") {
        return;
      }

      const response = await fetch("/api/tools", { credentials: "same-origin" });
      if (!response.ok) {
        return;
      }
      const tools = await response.json();

      for (const tool of tools) {
        await document.modelContext.registerTool({
          name: tool.name,
          description: tool.description,
          inputSchema: tool.inputSchema,
          execute: (input) => callTool(tool.name, input),
        });
      }
    } catch (e) {
      window.__webmcpRegisterError = e.toString();
    } finally {
      window.__webmcpReady = true;
    }
  }

  // Small, deliberately narrow API for the /demo page (and tests) to use -
  // every one of these still only ever touches document.modelContext from
  // inside THIS file, so the demo page's own script never references it
  // directly. Mirrors how a real browser-based agent would see and call
  // these tools: by name, through getTools()/executeTool(), nothing more.
  window.webmcpDemo = {
    isAvailable() {
      return !!(document.modelContext && typeof document.modelContext.registerTool === "function");
    },
    async listToolNames() {
      if (!this.isAvailable()) return [];
      const tools = await document.modelContext.getTools();
      return tools.map((t) => t.name);
    },
    async callTool(name, input) {
      if (!this.isAvailable()) {
        throw new Error("document.modelContext is not available in this browser/flag configuration");
      }
      const tools = await document.modelContext.getTools();
      const tool = tools.find((t) => t.name === name);
      if (!tool) {
        throw new Error("tool not registered on this page: " + name);
      }
      // executeTool() always returns its result as a JSON-stringified
      // string (confirmed by hand), even though execute() itself resolves
      // with a plain object - parsed back here so callers get a real value.
      const raw = await document.modelContext.executeTool(tool, input || {});
      return typeof raw === "string" ? JSON.parse(raw) : raw;
    },
  };

  registerExposedTools();
})();
