export const modelGroups = ['identity', 'generalization'] as const;
export type ModelGroup = (typeof modelGroups)[number];

export const modelDetails = {
  identity: {
    title: '인물 판정 모델',
    description:
      '대화와 일기에서 이름과 별칭이 같은 사람을 가리키는지 확인해요.',
    transfer: '1.37 GB',
    storage: '1.59 GB',
  },
  generalization: {
    title: '문장 일반화 모델',
    description: '문장 추상화를 켜면 민감한 단서를 줄인 문장을 제안해요.',
    transfer: '2.54 GB',
    storage: '2.60 GB',
  },
} as const;

export type ModelDownload = {
  status: 'missing' | 'downloading' | 'ready' | 'error';
  completedBytes: number;
  totalBytes: number;
  error?: string;
};

export type ModelDownloads = Record<ModelGroup, ModelDownload>;

export function requiredModel(
  downloads: ModelDownloads | undefined,
  ...groups: ModelGroup[]
) {
  return groups.find((group) => downloads?.[group].status !== 'ready');
}

export function modelError(code?: string) {
  switch (code) {
    case 'storage':
      return '기기 저장 공간을 확보한 뒤 다시 시도해 주세요.';
    case 'integrity':
      return '모델 파일을 확인하지 못했어요. 다시 다운로드해 주세요.';
    case 'source':
      return '모델 다운로드 서버의 주소를 확인해 주세요.';
    case 'storage_error':
      return '기기에 모델을 저장하지 못했어요. 저장 공간을 확인해 주세요.';
    default:
      return '연결이 끊겼거나 모델 서버에 닿지 못했어요. 연결 후 다시 시도해 주세요.';
  }
}
