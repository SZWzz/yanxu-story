'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const path = require('node:path');

const {
  resolveMacSigningConfig,
  entitlementsForFile,
  buildOsxSignOptions,
  buildNotarizeOptions,
} = require('../src/macos-signing');

test('resolveMacSigningConfig defaults to ad-hoc signing with no notarization', () => {
  const result = resolveMacSigningConfig({});
  assert.equal(result.mode, 'ad-hoc');
  assert.equal(result.identity, null);
  assert.equal(result.notarize, null);
});

test('resolveMacSigningConfig enables developer-id mode when MAC_CODESIGN_IDENTITY is provided', () => {
  const result = resolveMacSigningConfig({
    MAC_CODESIGN_IDENTITY: '  Developer ID Application: Example Org (TEAM123456)  ',
  });
  assert.equal(result.mode, 'developer-id');
  assert.equal(result.identity, 'Developer ID Application: Example Org (TEAM123456)');
  assert.equal(result.notarize, null);
});

test('resolveMacSigningConfig resolves API key, Apple ID, and keychain notarization strategies without guessing partial creds', () => {
  assert.deepEqual(
    resolveMacSigningConfig({
      MAC_CODESIGN_IDENTITY: 'Developer ID Application: Example (T1)',
      APPLE_API_KEY: '/keys/AuthKey.p8',
      APPLE_API_KEY_ID: 'KEYID12345',
      APPLE_API_ISSUER: '00000000-0000-0000-0000-000000000000',
    }).notarize,
    {
      appleApiKey: '/keys/AuthKey.p8',
      appleApiKeyId: 'KEYID12345',
      appleApiIssuer: '00000000-0000-0000-0000-000000000000',
    },
  );

  // Individual App Store Connect API keys omit issuer.
  assert.deepEqual(
    resolveMacSigningConfig({
      MAC_CODESIGN_IDENTITY: 'Developer ID Application: Example (T1)',
      APPLE_API_KEY: '/keys/AuthKey.p8',
      APPLE_API_KEY_ID: 'KEYID12345',
    }).notarize,
    {
      appleApiKey: '/keys/AuthKey.p8',
      appleApiKeyId: 'KEYID12345',
    },
  );

  assert.deepEqual(
    resolveMacSigningConfig({
      MAC_CODESIGN_IDENTITY: 'Developer ID Application: Example (T1)',
      APPLE_ID: 'dev@example.com',
      APPLE_APP_SPECIFIC_PASSWORD: 'xxxx-xxxx-xxxx-xxxx',
      APPLE_TEAM_ID: 'TEAM123456',
    }).notarize,
    {
      appleId: 'dev@example.com',
      appleIdPassword: 'xxxx-xxxx-xxxx-xxxx',
      teamId: 'TEAM123456',
    },
  );

  assert.deepEqual(
    resolveMacSigningConfig({
      MAC_CODESIGN_IDENTITY: 'Developer ID Application: Example (T1)',
      APPLE_KEYCHAIN_PROFILE: 'yanxu-notary',
      APPLE_KEYCHAIN: '/path/to/keychain',
    }).notarize,
    {
      keychainProfile: 'yanxu-notary',
      keychain: '/path/to/keychain',
    },
  );

  // Partial credentials must never trigger a broken notarization attempt.
  assert.equal(
    resolveMacSigningConfig({
      MAC_CODESIGN_IDENTITY: 'Developer ID Application: Example (T1)',
      APPLE_ID: 'dev@example.com',
    }).notarize,
    null,
  );
  assert.equal(
    resolveMacSigningConfig({
      MAC_CODESIGN_IDENTITY: 'Developer ID Application: Example (T1)',
      APPLE_API_KEY: '/keys/AuthKey.p8',
    }).notarize,
    null,
  );
});

test('entitlementsForFile assigns sidecar entitlements to bundled Python sidecar binaries and app entitlements elsewhere', () => {
  const appPlist = path.resolve('/repo/desktop/signing/entitlements.mac.plist');
  const sidecarPlist = path.resolve('/repo/desktop/signing/entitlements.sidecar.plist');

  assert.equal(
    entitlementsForFile('/out/Yanxu Story.app/Contents/Resources/sidecar/yanxu-sidecar', { appPlist, sidecarPlist }),
    sidecarPlist,
  );
  assert.equal(
    entitlementsForFile('/out/Yanxu Story.app/Contents/Resources/sidecar/_internal/libpython3.12.dylib', { appPlist, sidecarPlist }),
    sidecarPlist,
  );
  assert.equal(
    entitlementsForFile('/out/Yanxu Story.app/Contents/MacOS/Yanxu Story', { appPlist, sidecarPlist }),
    appPlist,
  );
  assert.equal(
    entitlementsForFile('/out/Yanxu Story.app/Contents/Frameworks/Yanxu Story Helper.app', { appPlist, sidecarPlist }),
    appPlist,
  );
});

test('buildOsxSignOptions enables hardenedRuntime without --deep and buildNotarizeOptions attaches appPath', () => {
  const appPlist = path.resolve('/repo/desktop/signing/entitlements.mac.plist');
  const sidecarPlist = path.resolve('/repo/desktop/signing/entitlements.sidecar.plist');
  const signing = resolveMacSigningConfig({
    MAC_CODESIGN_IDENTITY: 'Developer ID Application: Example (T1)',
    APPLE_KEYCHAIN_PROFILE: 'yanxu-notary',
  });

  const signOpts = buildOsxSignOptions('/out/Yanxu Story.app', signing, {
    appEntitlementsPath: appPlist,
    sidecarEntitlementsPath: sidecarPlist,
  });
  assert.equal(signOpts.app, '/out/Yanxu Story.app');
  assert.equal(signOpts.platform, 'darwin');
  assert.equal(signOpts.identity, 'Developer ID Application: Example (T1)');
  assert.equal(signOpts.strictVerify, true);
  assert.equal(signOpts.identityValidation, true);
  const sidecarFileOpts = signOpts.optionsForFile('/out/Yanxu Story.app/Contents/Resources/sidecar/yanxu-sidecar');
  assert.equal(sidecarFileOpts.hardenedRuntime, true);
  assert.equal(sidecarFileOpts.entitlements, sidecarPlist);
  assert.equal(sidecarFileOpts.additionalArguments, undefined);

  const mainFileOpts = signOpts.optionsForFile('/out/Yanxu Story.app');
  assert.equal(mainFileOpts.hardenedRuntime, true);
  assert.equal(mainFileOpts.entitlements, appPlist);

  const notarizeOpts = buildNotarizeOptions('/out/Yanxu Story.app', signing);
  assert.deepEqual(notarizeOpts, {
    appPath: '/out/Yanxu Story.app',
    keychainProfile: 'yanxu-notary',
  });
  assert.equal(buildNotarizeOptions('/out/Yanxu Story.app', resolveMacSigningConfig({})), null);
});
