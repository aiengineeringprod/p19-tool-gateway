# ADR 0002: MCP tool-call semantics without an MCP transport

## Status
Accepted for P19. Revisit when an MCP server is required by a consuming client.

## Context
The PRD asks for alignment with MCP tool-call semantics and the official `mcp` Python SDK. A full
MCP server adds a JSON-RPC transport, session handling and capability negotiation. Those are not
the learning goal of this project, which is the gateway's controls.

## Decision
- Use MCP's data shapes: a `Tool` definition with `name`, `title`, `description`, `inputSchema` and
  `annotations`, and a `CallToolResult` with `content`, `structuredContent` and `isError`.
- Report tool execution failures inside the result with `isError: true`, as the MCP specification
  describes, and keep request-level failures as HTTP errors.
- Validate these shapes in contract tests with the official `mcp.types` models.
- Do not expose a JSON-RPC MCP endpoint in this project.

## Consequences
- Clients can reuse MCP-typed parsers. The transport is still an open item.
- The HTTP API is not a drop-in MCP server. A future adapter can wrap this gateway behind
  `tools/list` and `tools/call` without changing the policy code.
