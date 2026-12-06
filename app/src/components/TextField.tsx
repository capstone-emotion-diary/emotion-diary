import { useState, type Ref } from 'react';
import {
  StyleSheet,
  Text,
  TextInput,
  View,
  type TextInputProps,
} from 'react-native';

import { colors, radius, typography } from '../theme/tokens';

type TextFieldProps = Omit<TextInputProps, 'style'> & {
  label: string;
  inputRef?: Ref<TextInput>;
};

// 라벨이 있는 한 줄 입력칸. 로그인 등에서 사용.
export function TextField({
  inputRef,
  label,
  onFocus,
  onBlur,
  ...rest
}: TextFieldProps) {
  const [focused, setFocused] = useState(false);
  return (
    <View style={styles.wrap}>
      <Text style={[typography.labelMedium, styles.label]}>{label}</Text>
      <TextInput
        ref={inputRef}
        accessibilityLabel={label}
        placeholderTextColor={colors.textTertiary}
        onFocus={(e) => {
          setFocused(true);
          onFocus?.(e);
        }}
        onBlur={(e) => {
          setFocused(false);
          onBlur?.(e);
        }}
        style={[styles.field, focused && styles.focused]}
        {...rest}
      />
    </View>
  );
}

const styles = StyleSheet.create({
  wrap: {
    alignSelf: 'stretch',
    gap: 6,
  },
  label: {
    color: colors.textSecondary,
  },
  field: {
    ...typography.bodyLarge,
    // TextInput 은 lineHeight 를 주면 플랫폼마다 세로 정렬이 어긋나서 뺀다.
    lineHeight: undefined,
    height: 48,
    paddingHorizontal: 16,
    paddingVertical: 0,
    borderRadius: radius.r12,
    borderWidth: 1,
    borderColor: colors.borderDefault,
    backgroundColor: colors.bgSurface,
    color: colors.textPrimary,
  },
  focused: {
    borderColor: colors.brandPrimary,
  },
});
