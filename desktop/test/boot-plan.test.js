'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');

const { needsSwitchConfirmation, planBoot } = require('../src/boot-plan');

test('no settings means first-run: the backend is not started', () => {
  assert.deepEqual(planBoot({ settings: null }), { kind: 'first-run', reason: 'no-settings' });
  assert.deepEqual(planBoot({ settings: { version: 1, workspaceRoot: null } }), {
    kind: 'first-run',
    reason: 'no-workspace',
  });
  assert.deepEqual(planBoot({ settings: { version: 1, workspaceRoot: '   ' } }), {
    kind: 'first-run',
    reason: 'no-workspace',
  });
});

test('a recorded workspace starts the engine at that exact absolute path', () => {
  assert.deepEqual(
    planBoot({ settings: { version: 1, workspaceRoot: '/Users/author/Vault' } }),
    { kind: 'start', workspaceRoot: '/Users/author/Vault', reason: 'saved-workspace' },
  );
});

test('the packaged smoke hook overrides a missing settings file', () => {
  assert.deepEqual(planBoot({ settings: null, smokeWorkspace: '/tmp/smoke-vault' }), {
    kind: 'start',
    workspaceRoot: '/tmp/smoke-vault',
    reason: 'smoke',
  });
});

test('switching asks for confirmation only for a real change', () => {
  assert.equal(needsSwitchConfirmation('/a', '/b'), true);
  assert.equal(needsSwitchConfirmation('/a', '/a'), false);
  assert.equal(needsSwitchConfirmation(null, '/b'), false);
  assert.equal(needsSwitchConfirmation('/a', null), false);
});
