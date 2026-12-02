'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');

const { expectedArchFor, readBinaryArch, readBinaryPlatform } = require('../src/binary-arch');

function tempBinary(bytes) {
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), 'yanxu-arch-'));
  const file = path.join(directory, 'binary');
  fs.writeFileSync(file, Buffer.from(bytes));
  return file;
}

function macho(cpu) {
  const buffer = Buffer.alloc(32);
  buffer.writeUInt32LE(0xfeedfacf, 0);
  buffer.writeUInt32LE(cpu, 4);
  return buffer;
}

test('reads thin Mach-O slices', () => {
  assert.equal(readBinaryArch(tempBinary(macho(0x0100000c))), 'arm64');
  assert.equal(readBinaryArch(tempBinary(macho(0x01000007))), 'x64');
});

test('reports a universal Mach-O instead of guessing a slice', () => {
  const buffer = Buffer.alloc(32);
  buffer.writeUInt32BE(0xcafebabe, 0);
  assert.equal(readBinaryArch(tempBinary(buffer)), 'universal');
});

test('reads Windows PE machines', () => {
  const buffer = Buffer.alloc(256);
  buffer.write('MZ', 0, 'latin1');
  buffer.writeUInt32LE(0x80, 0x3c);
  buffer.write('PE\0\0', 0x80, 'latin1');
  buffer.writeUInt16LE(0x8664, 0x84);
  assert.equal(readBinaryArch(tempBinary(buffer)), 'x64');
  buffer.writeUInt16LE(0xaa64, 0x84);
  assert.equal(readBinaryArch(tempBinary(buffer)), 'arm64');
});

test('reads Linux ELF64 machines and distinguishes them from macOS', () => {
  const buffer = Buffer.alloc(64);
  buffer.set([0x7f, 0x45, 0x4c, 0x46, 2, 1]);
  buffer.writeUInt16LE(62, 18);
  const linux = tempBinary(buffer);
  assert.equal(readBinaryArch(linux), 'x64');
  assert.equal(readBinaryPlatform(linux), 'linux');
  buffer.writeUInt16LE(183, 18);
  assert.equal(readBinaryArch(tempBinary(buffer)), 'arm64');
  assert.equal(readBinaryPlatform(tempBinary(macho(0x0100000c))), 'darwin');
  assert.equal(readBinaryPlatform(tempBinary(Buffer.from('not a binary'))), 'unknown');
});

test('truncated or forged PE and unsupported ELF headers are refused', () => {
  assert.equal(readBinaryArch(tempBinary(Buffer.from('MZ123456'))), 'unknown');
  const buffer = Buffer.alloc(256);
  buffer.write('MZ');
  buffer.writeUInt32LE(0x80, 0x3c);
  buffer.writeUInt16LE(0x8664, 0x84);
  assert.equal(readBinaryArch(tempBinary(buffer)), 'unknown');
  assert.equal(readBinaryPlatform(tempBinary(buffer)), 'unknown');
  buffer.set([0x7f, 0x45, 0x4c, 0x46, 1, 1]);
  assert.equal(readBinaryArch(tempBinary(buffer)), 'unknown');
});

test('an unreadable or unknown file is not silently treated as a match', () => {
  assert.equal(readBinaryArch('/nonexistent/yanxu-sidecar'), 'unknown');
  assert.equal(readBinaryArch(tempBinary(Buffer.from('not a binary'))), 'unknown');
});

test('forge arch names map onto the two architectures this round ships', () => {
  assert.equal(expectedArchFor('arm64'), 'arm64');
  assert.equal(expectedArchFor('x64'), 'x64');
  assert.equal(expectedArchFor('ia32'), 'x64');
  assert.equal(expectedArchFor('mips'), null);
});
