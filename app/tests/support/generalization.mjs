// Test double only. Production defaults to fail-closed native generalization.
export const testGeneralizer = {
  identity: 'scripted-generalization-v1',
  async protect(message) {
    return structuredClone(message);
  },
};
