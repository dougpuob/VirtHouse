import assert from "node:assert/strict";
import { test } from "node:test";
import { commands, searchCommands } from "../src/vhCli.mjs";

test("the reference covers public CLI commands and provides copyable examples", () => {
  assert.deepEqual(commands.map(c => c.name), ["vh vm list", "vh exec", "vh cp", "vh device", "vh run", "vh help"]);
  for (const command of commands) {
    assert.ok(command.examples.length);
    for (const [, text] of command.examples) assert.match(text, /^(?:env -u VH_HOST -u VH_TOKEN )?vh /);
  }
});

test("search includes shared flags, translated descriptions and examples", () => {
  const names = query => searchCommands(query).map(command => command.name);
  assert.deepEqual(names(" --timeout "), ["vh exec", "vh run"]);
  assert.deepEqual(names("VM  --download"), ["vh run"]);
  assert.deepEqual(names("遞迴"), ["vh cp"]);
  assert.deepEqual(names("unittest"), ["vh exec"]);
  assert.deepEqual(names("nonexistent"), []);
  assert.equal(searchCommands("  ").length, commands.length);
});
