export const States = Object.freeze({
  queued: "等待执行", done: "已完成", failed: "执行失败",
});

export const RecoveryStates = Object.freeze({
  queued: "等待恢复", applying: "回放变更中", verifying: "核验中",
  published: "核验通过 · 已发布", failed: "核验未通过",
});

export const Simulations = Object.freeze({
  missing_segment: "演练注入 · 备份缺段",
  fingerprint_mismatch: "演练注入 · 签核指纹不符",
});

export const Actions = Object.freeze({
  create_case: "登记资料", enqueue: "提交执行", done: "执行完成", failed: "执行失败", review: "复核签署",
  delete_case: "删除资料", seal_backup: "封存备份段",
  recover_start: "发起时点恢复", recover_publish: "恢复核验通过", recover_fail: "恢复核验未通过",
});
