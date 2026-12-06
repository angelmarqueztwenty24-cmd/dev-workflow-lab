const test = require("node:test");
const assert = require("node:assert");
const { greet } = require("./greet");

test("greet says hello", () => {
  assert.strictEqual(greet("Ada"), "Hello, Ada!");
});
