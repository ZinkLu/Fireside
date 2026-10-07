import { createTypedClient } from "./typedClient";

/** Compiled by typecheck; never called. These invalid requests must remain errors. */
export function checkGeneratedContract() {
  const client = createTypedClient();
  void client.GET("/api/v1/settings/model-defaults");
  // @ts-expect-error Unknown API paths must fail at compile time.
  void client.GET("/api/v1/no-such-resource");
  // @ts-expect-error A generated path requires its channel identifier.
  void client.GET("/api/v1/channels/{channel_id}/screen");
  // @ts-expect-error Window sizes are numeric in the server contract.
  void client.GET("/api/v1/channels/{channel_id}/screen", { params: { path: { channel_id: "chn_example" }, query: { limit_acts: "six" } } });
  // @ts-expect-error Model defaults are strings rather than numeric model IDs.
  void client.PUT("/api/v1/settings/model-defaults", { body: { default: 42 } });
}
