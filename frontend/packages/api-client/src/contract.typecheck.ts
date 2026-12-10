import { createTypedClient } from "./typedClient";

/** Compiled by typecheck; never called. These invalid requests must remain errors. */
export function checkGeneratedContract() {
  const client = createTypedClient();
  void client.GET("/api/v1/models");
  void client.GET("/api/v1/runtime/policy");
  // @ts-expect-error Operational defaults APIs were deleted with DB-backed settings.
  void client.GET("/api/v1/settings/model-defaults");
  // @ts-expect-error Unknown API paths must fail at compile time.
  void client.GET("/api/v1/no-such-resource");
  // @ts-expect-error A generated path requires its game identifier.
  void client.GET("/api/v1/games/{game_id}/events");
  // @ts-expect-error Page sizes are numeric in the server contract.
  void client.GET("/api/v1/games/{game_id}/events", { params: { path: { game_id: "gam_example" }, query: { limit: "six" } } });
  // @ts-expect-error The YAML model registry is read-only at runtime.
  void client.POST("/api/v1/models", { body: { id: "openai:custom" } });
}
