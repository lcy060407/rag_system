import { test } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import ts from 'typescript';
const moduleUnderTest={exports:{}};
new Function('exports',ts.transpile(fs.readFileSync(new URL('../src/lib/answerDisplay.ts', import.meta.url),'utf8'),{module:ts.ModuleKind.CommonJS}))(moduleUnderTest.exports);
const {answerDisplay}=moduleUnderTest.exports;
test('hide internal markers while retaining prose and image references',()=>{
 assert.equal(answerDisplay('模拟信号 [[doc-0fd636384e3fc04f65cba4239b5a9f99-chunk-005]]。\n数字 [file.pdf:chunk-abc:1]。[[image:figure-1]]'),'模拟信号。\n数字。[[image:figure-1]]');
});
test('preserve math, links, code and legitimate brackets',()=>{
 const text='`[chunk-123]`\n```js\nconst x="[doc-abcdef]"\n```\n$x[2]$ \\(x[1]\\) [参考](https://example.com)';
 assert.equal(answerDisplay(text),text);
});
test('hide an unfinished streaming identifier until its closing bracket arrives',()=>{
 assert.equal(answerDisplay('正文 [[doc-123456-chun',true),'正文 ');
 assert.equal(answerDisplay('正文 [[doc-123456-chunk-005]]完成',true),'正文完成');
 assert.equal(answerDisplay('正文 [[image:figure',true),'正文 [[image:figure');
});

test('remove numbered references only with matching evidence, preserving math and links',()=>{
 assert.equal(answerDisplay('答案[1]。$x[1]$ [2](https://example.com) [99]',false,2),'答案。$x[1]$ [2](https://example.com) [99]');
});
