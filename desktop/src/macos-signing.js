'use strict';

/**
 * Pure configuration builders for macOS Developer ID signing and notarization.
 *
 * Without `MAC_CODESIGN_IDENTITY`, packaging continues to use ad-hoc signing
 * for local/CI builds (including unsigned releases). With a Developer ID identity, `forge.config.js`
 * runs `@electron/osx-sign` (inside-out, hardened runtime, no `--deep`) after
 * `relocateResourceSymlinks`, and optionally submits the signed bundle to Apple
 * notarization when a complete credential strategy is present.
 */

const path = require('node:path');

function clean(value) {
  const text = String(value || '').trim();
  return text || null;
}

function resolveNotarizeCredentials(env = {}) {
  const appleApiKey = clean(env.APPLE_API_KEY);
  const appleApiKeyId = clean(env.APPLE_API_KEY_ID);
  const appleApiIssuer = clean(env.APPLE_API_ISSUER);
  if (appleApiKey && appleApiKeyId) {
    return {
      appleApiKey,
      appleApiKeyId,
      ...(appleApiIssuer ? { appleApiIssuer } : {}),
    };
  }

  const appleId = clean(env.APPLE_ID);
  const appleIdPassword = clean(env.APPLE_APP_SPECIFIC_PASSWORD);
  const teamId = clean(env.APPLE_TEAM_ID);
  if (appleId && appleIdPassword && teamId) {
    return { appleId, appleIdPassword, teamId };
  }

  const keychainProfile = clean(env.APPLE_KEYCHAIN_PROFILE);
  if (keychainProfile) {
    const keychain = clean(env.APPLE_KEYCHAIN);
    return {
      keychainProfile,
      ...(keychain ? { keychain } : {}),
    };
  }

  return null;
}

function resolveMacSigningConfig(env = {}) {
  const identity = clean(env.MAC_CODESIGN_IDENTITY);
  if (!identity) {
    return { mode: 'ad-hoc', identity: null, notarize: null };
  }
  return {
    mode: 'developer-id',
    identity,
    notarize: resolveNotarizeCredentials(env),
  };
}

function entitlementsForFile(filePath, { appPlist, sidecarPlist }) {
  const normalized = String(filePath || '').split(path.sep).join('/');
  if (
    normalized.includes('/Contents/Resources/sidecar/') ||
    normalized.includes('/Contents/Resources/llama/')
  ) {
    return sidecarPlist;
  }
  return appPlist;
}

function buildOsxSignOptions(appPath, signing, { appEntitlementsPath, sidecarEntitlementsPath }) {
  if (!signing || signing.mode !== 'developer-id' || !signing.identity) {
    throw new Error('Developer ID signing identity is required for osx-sign options');
  }
  return {
    app: appPath,
    platform: 'darwin',
    identity: signing.identity,
    identityValidation: true,
    strictVerify: true,
    optionsForFile: (filePath) => ({
      hardenedRuntime: true,
      entitlements: entitlementsForFile(filePath, {
        appPlist: appEntitlementsPath,
        sidecarPlist: sidecarEntitlementsPath,
      }),
    }),
  };
}

function buildNotarizeOptions(appPath, signing) {
  if (!signing || signing.mode !== 'developer-id' || !signing.notarize) {
    return null;
  }
  return {
    appPath,
    ...signing.notarize,
  };
}

module.exports = {
  resolveMacSigningConfig,
  entitlementsForFile,
  buildOsxSignOptions,
  buildNotarizeOptions,
};
