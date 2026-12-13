import test from "node:test";
import assert from "node:assert/strict";
import { parseAttributeValue } from "./json.ts";

test("schema hints preserve document text and free-form table values keep their JSON types", () => {
  assert.equal(parseAttributeValue("001", "number"), 1);
  assert.equal(parseAttributeValue("false", "text"), "false");
  assert.equal(parseAttributeValue("01", "select"), "01");
  assert.equal(parseAttributeValue("false", "boolean"), false);
  assert.deepEqual(parseAttributeValue('{"roll":[2,true,null]}'), { roll: [2, true, null] });
  assert.equal(parseAttributeValue("unquoted"), "unquoted");
  assert.equal(parseAttributeValue(""), "");
});
