// Review freezes the fields, not the independent reviewer's publish action.
export function canPublish(version, canEdit, platform, ready) {
  if (!canEdit || !ready || !version?.active || version.digest) return false
  const review = version.review
  if (!review) return !!platform
  return review.state === 'pending' && review.mine === false
}
