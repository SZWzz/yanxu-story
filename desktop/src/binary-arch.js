'use strict';

/**
 * Read the CPU architecture and OS format from Mach-O, PE or ELF executables.
 *
 * The desktop package ships a *prebuilt* Python sidecar per architecture, so a
 * stale `desktop/resources/sidecar` from another build is the easiest way to
 * ship an installer that dies on launch with "bad CPU type". The Forge hook in
 * `forge.config.js` compares this value with the target arch and refuses to
 * package a mismatch instead of discovering it on an author's machine.
 */

const fs = require('node:fs');

const MACHO_64_LE = 0xfeedfacf;
const MACHO_FAT = 0xcafebabe;
const CPU_TYPE_X86_64 = 0x01000007;
const CPU_TYPE_ARM64 = 0x0100000c;
const PE_MACHINE_X64 = 0x8664;
const PE_MACHINE_ARM64 = 0xaa64;

function readHeader(filePath) {
  let header;
  try {
    const fd = fs.openSync(filePath, 'r');
    try {
      header = Buffer.alloc(4096);
      const read = fs.readSync(fd, header, 0, header.length, 0);
      header = header.subarray(0, read);
    } finally {
      fs.closeSync(fd);
    }
  } catch {
    return Buffer.alloc(0);
  }
  return header;
}

function readBinaryArch(filePath) {
  const header = readHeader(filePath);
  if (header.length < 8) return 'unknown';

  // FAT_MAGIC/FAT_MAGIC_64 are stored big-endian; thin Mach-O headers are
  // little-endian on the architectures we ship.
  const fatMagic = header.readUInt32BE(0);
  if (fatMagic === MACHO_FAT || fatMagic === 0xcafebabf) return 'universal';

  const magic = header.readUInt32LE(0);
  if (magic === MACHO_64_LE) {
    const cpu = header.readUInt32LE(4);
    if (cpu === CPU_TYPE_ARM64) return 'arm64';
    if (cpu === CPU_TYPE_X86_64) return 'x64';
    return 'unknown';
  }

  if (header.length >= 64 && header.subarray(0, 4).equals(Buffer.from([0x7f, 0x45, 0x4c, 0x46])) && header[4] === 2 && header[5] === 1) {
    const machine = header.readUInt16LE(18);
    if (machine === 62) return 'x64';
    if (machine === 183) return 'arm64';
    return 'unknown';
  }

  if (header.length >= 64 && header[0] === 0x4d && header[1] === 0x5a) {
    const offset = header.readUInt32LE(0x3c);
    if (offset >= 64 && offset + 6 <= header.length && header.toString('latin1', offset, offset + 4) === 'PE\0\0') {
      const machine = header.readUInt16LE(offset + 4);
      if (machine === PE_MACHINE_X64) return 'x64';
      if (machine === PE_MACHINE_ARM64) return 'arm64';
    }
  }
  return 'unknown';
}

function readBinaryPlatform(filePath) {
  const header = readHeader(filePath);
  if (header.length < 8) return 'unknown';
  const magic = header.readUInt32BE(0);
  if (magic === MACHO_FAT || magic === 0xcafebabf || header.readUInt32LE(0) === MACHO_64_LE) return 'darwin';
  if (header.length >= 64 && header.subarray(0, 4).equals(Buffer.from([0x7f, 0x45, 0x4c, 0x46])) && header[4] === 2 && header[5] === 1) return 'linux';
  if (header.length >= 64 && header.toString('latin1', 0, 2) === 'MZ') {
    const offset = header.readUInt32LE(0x3c);
    if (offset >= 64 && offset + 6 <= header.length && header.toString('latin1', offset, offset + 4) === 'PE\0\0') return 'win32';
  }
  return 'unknown';
}

function expectedArchFor(forgeArch) {
  if (forgeArch === 'arm64') return 'arm64';
  if (forgeArch === 'x64' || forgeArch === 'ia32') return 'x64';
  return null;
}

module.exports = { expectedArchFor, readBinaryArch, readBinaryPlatform };
