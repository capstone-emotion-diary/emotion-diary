import { CredentialsScreen } from './LoginScreen';

export function SignupScreen({
  onBack,
  onSignedUp,
}: {
  onBack: () => void;
  onSignedUp?: () => void;
}) {
  return (
    <CredentialsScreen mode="signup" onBack={onBack} onSuccess={onSignedUp} />
  );
}
