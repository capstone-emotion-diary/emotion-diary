import { requireNativeModule } from 'expo';
import { conversationNative } from '../../modules/local-identity';
import { nativeStorage } from '../../modules/local-identity/background';
import { emptyMemory } from '../../modules/local-identity/pipeline-types';
import {
  exportNames,
  importNames,
  recoveryBinding,
  type RecoveryOwner,
} from '../../modules/local-identity/recovery';

interface NativeBackup {
  exportIdentityBackup(
    binding: string,
    password: string,
    json: string,
  ): Promise<boolean>;
  importIdentityBackup(
    binding: string,
    password: string,
  ): Promise<string | null>;
  eraseIdentityMemory(scope: string, empty: string): Promise<void>;
}

export async function deviceBackup(
  owner: RecoveryOwner,
  mode: 'export' | 'import',
  password: string,
) {
  const file = requireNativeModule<NativeBackup>('LocalIdentity');
  const storage = nativeStorage(conversationNative());
  const binding = recoveryBinding(owner);
  if (mode === 'export') {
    const { state } = await storage.read(owner.account);
    return file.exportIdentityBackup(
      binding,
      password,
      exportNames(state, owner),
    );
  }
  const json = await file.importIdentityBackup(binding, password);
  if (json === null) return false;
  await importNames(storage, owner, json);
  return true;
}

export const eraseDeviceIdentity = (account: string) =>
  requireNativeModule<NativeBackup>('LocalIdentity').eraseIdentityMemory(
    account,
    JSON.stringify(emptyMemory()),
  );
