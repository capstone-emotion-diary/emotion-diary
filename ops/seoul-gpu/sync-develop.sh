#!/usr/bin/env bash
set -euo pipefail
umask 027
bucket=emotion-diary-gpu-releases-516387401043-sydney
args=(--region ap-southeast-2 --bucket "$bucket" --key develop.bundle --expected-bucket-owner 516387401043)
dir=/srv/emotion-diary/repository
bundle=/run/emotion-diary-git/develop.bundle
as_repo_user=(runuser -u diary-sync -- git)
current=$(aws s3api head-object "${args[@]}" --query Metadata.commit --output text)
if [[ -d "$dir/.git" && "$("${as_repo_user[@]}" -C "$dir" rev-parse HEAD)" == "$current" ]]; then
  exit 0
fi
commit=$(aws s3api get-object "${args[@]}" --checksum-mode ENABLED --query Metadata.commit --output text "$bundle")
chgrp diary-sync "$bundle"
chmod 0640 "$bundle"
ref=$("${as_repo_user[@]}" bundle list-heads "$bundle" refs/heads/develop)
[[ "$commit" =~ ^[0-9a-f]{40}$ && "$ref" == "$commit refs/heads/develop" ]]
if [[ -d "$dir/.git" ]]; then
  [[ "$("${as_repo_user[@]}" -C "$dir" branch --show-current)" == develop ]]
  "${as_repo_user[@]}" -C "$dir" pull --ff-only "$bundle" refs/heads/develop
else
  "${as_repo_user[@]}" clone --single-branch --branch develop "$bundle" "$dir"
fi
[[ "$("${as_repo_user[@]}" -C "$dir" rev-parse HEAD)" == "$commit" ]]
echo "Synced develop at $commit"
