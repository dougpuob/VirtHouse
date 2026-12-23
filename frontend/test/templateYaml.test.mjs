import assert from "node:assert/strict";
import { test } from "node:test";
import { createText, readTemplate, updateText } from "../src/templateYaml.mjs";

const source = `# Keep the shared settings
id: example
title: Test
include:
  - _common/defaults.yaml
cpus: "2"
floppy_files:
  answer.xml: &answer |
    <answer />
cd_files:
  answer.xml: *answer
provisioners:
  - type: shell
    script: |
      echo hello
`;

test("field edits preserve comments, includes, anchors and scripts", () => {
  const doc = readTemplate(source);
  assert.equal(updateText(doc, ["cpus"], "8"), source.replace('"2"', '"8"'));
  assert.equal(doc.get("cpus"), "2");
  const text = updateText(doc, ["provisioners", 0, "script"], "echo one\necho two\n");
  assert.equal(text, source.replace("echo hello", "echo one\n      echo two"));
  const next = updateText(doc, ["floppy_files", "answer.xml"], "<edited />\n");
  assert.equal(readTemplate(next).toJS().cd_files["answer.xml"], "<edited />\n");
});

test("new and duplicate use distinct IDs and retain YAML strings", () => {
  const doc = readTemplate(createText("my-new", "Demo: OS"));
  assert.equal(doc.get("title"), "Demo: OS");
  assert.equal(doc.get("id"), "my-new");
  const copy = createText("my-copy", "Yes", source);
  assert.match(copy, /title: "Yes"/);
  assert.deepEqual(readTemplate(copy).toJS(), { ...readTemplate(source).toJS(), id: "my-copy", title: "Yes" });
});

test("adding and removing list items keeps them as YAML lists", () => {
  const added = readTemplate(updateText(readTemplate(source), ["include", 1], "other.yaml"));
  assert.deepEqual(added.toJS().include, ["_common/defaults.yaml", "other.yaml"]);
  assert.deepEqual(readTemplate(updateText(added, ["include", 0], undefined)).toJS().include, ["other.yaml"]);
});

test("invalid documents cannot be converted to fields", () => {
  for (const text of ["title: [", "- item", "title: one\ntitle: two", ""]) {
    assert.throws(() => readTemplate(text));
  }
});

test("duplicate overrides inherited ID and title locally", () => {
  const copy = createText("custom", "My OS", "include: base.yaml\n");
  assert.deepEqual(readTemplate(copy).toJS(), { include: "base.yaml", id: "custom", title: "My OS" });
});

test("new steps and attached files support multiline bodies", () => {
  let doc = readTemplate(createText("test", "New OS"));
  const edit = (path, value) => { doc = readTemplate(updateText(doc, path, value)); };
  edit(["provisioners", 0], { type: "shell", script: "" });
  edit(["provisioners", 0, "script"], "echo hello\necho world");
  edit(["cd_files"], {});
  edit(["cd_files", "setup.txt"], "one\ntwo");
  assert.equal(doc.toJS().cd_files["setup.txt"], "one\ntwo");
  assert.equal(doc.toJS().provisioners[0].script, "echo hello\necho world");
  edit(["provisioners", 0], undefined);
  assert.deepEqual(doc.toJS().provisioners, []);
});
