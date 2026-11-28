import { api } from "../api/workbench.js";
import { errorText, field } from "../components/common/fields.js";
import { empty, pageHeading, section } from "../components/common/panel.js";
import { table } from "../components/common/table.js";
import { RecoveryStates, Simulations } from "../constants/states.js";
import { poll } from "../hooks/poll.js";
import { submit } from "../hooks/submit.js";
import { el } from "../utils/dom.js";
import { download, time } from "../utils/format.js";

const ACTIVE = new Set(["queued", "applying", "verifying"]);
const short = digest => digest ? `${digest.slice(0, 12)}…` : "—";

function badge(value) {
  return el("span", {class: `status state-${value}`, "data-state": value}, RecoveryStates[value] || value);
}

function localInputValue(seconds) {
  const date = new Date(seconds * 1000);
  date.setMinutes(date.getMinutes() - date.getTimezoneOffset());
  return date.toISOString().slice(0, 16);
}

function recoveryForm(journal) {
  const form = el("form", {class: "queue-form", id: "recovery-form"},
    field("恢复时点", el("input", {
      name: "target", type: "datetime-local", required: true,
      min: journal.first_at ? localInputValue(journal.first_at) : null,
      value: journal.last_at ? localInputValue(journal.last_at) : null,
    }), `可恢复范围：${time(journal.first_at)} 至 ${time(journal.last_at)}，且须有备份段覆盖`),
    field("演练注入", el("select", {name: "simulate"},
      el("option", {value: ""}, "不注入（正常恢复）"),
      Object.entries(Simulations).map(([value, label]) => el("option", {value}, label)))),
    el("button", {type: "submit"}, "发起时点恢复"), errorText());
  submit(form, async values => {
    const target = values.get("target");
    const target_at = Math.floor(new Date(target).getTime() / 1000);
    if (!Number.isFinite(target_at)) throw new Error("请选择有效的恢复时点");
    const simulate = values.get("simulate") || null;
    await api.startRecovery({target_at, simulate});
    window.dispatchEvent(new Event("hashchange"));
  });
  return form;
}

function jobsTable(jobs) {
  return table(["编号", "恢复时点", "状态", "回放进度", "演练注入", "发起", "结果"], jobs.map(job => [
    job.id, time(job.target_at), el("span", {"data-recovery": job.id}, badge(job.status)),
    `${job.progress_seq}/${job.target_seq}`, job.simulate ? Simulations[job.simulate] : "—",
    `${job.actor} · ${time(job.created_at)}`,
    job.status === "published" ? `核验通过 · ${time(job.finished_at)}` : job.failure || "进行中",
  ]), "恢复任务");
}

function pointSummary(point) {
  const report = point.report || {};
  const coverage = report.coverage || {};
  return el("dl", {class: "metrics"},
    el("div", {}, el("dt", {}, "恢复时点"), el("dd", {}, time(point.target_at))),
    el("div", {}, el("dt", {}, "核验通过"), el("dd", {}, time(point.verified_at))),
    el("div", {}, el("dt", {}, "备份覆盖"), el("dd", {}, `变更 1–${coverage.last_seq ?? "—"} · ${coverage.segments ?? "—"} 段`)),
    el("div", {}, el("dt", {}, "恢复条目"), el("dd", {}, Object.values(report.restored || {}).reduce((sum, n) => sum + n, 0))));
}

function evidenceSections(evidence) {
  const point = evidence.recovery_point;
  const exportButton = run => el("button", {class: "quiet", type: "button", onclick: async event => {
    event.target.disabled = true;
    try {
      await download(await api.drillExport(run.id), `drill-evidence-${run.id}.json`);
    } finally {
      event.target.disabled = false;
    }
  }}, "导出");
  return [
    section("当前恢复时点", pointSummary(point),
      el("p", {class: "empty"}, `由 ${point.actor} 发起，${time(point.published_at)} 发布。演练区为只读副本，与现场互不影响。`)),
    section("资料（恢复副本）", evidence.cases.length ? table(["编号", "名称", "登记人", "证据指纹"],
      evidence.cases.map(item => [item.code, item.title, item.created_by, short(item.row_digest)]), "恢复的资料") :
      empty("该时点没有资料。")),
    section("执行批次（恢复副本）", evidence.runs.length ? table(["编号", "资料", "状态", "证据指纹", "操作"],
      evidence.runs.map(item => {
        const owner = evidence.cases.find(entry => entry.id === item.case_id);
        return [item.id, owner ? owner.title : `#${item.case_id}`, item.status, short(item.row_digest), exportButton(item)];
      }), "恢复的批次") : empty("该时点没有执行批次。")),
    section("复核签核（恢复副本）", evidence.reviews.length ? table(["批次", "签署人", "意见", "签署时间", "证据指纹"],
      evidence.reviews.map(item => [item.run_id, item.actor, item.note, time(item.created_at), short(item.row_digest)]),
      "恢复的签核") : empty("该时点没有签核。")),
  ];
}

export async function drillPage(config, user, route, signal) {
  const operator = user.role === "operator";
  const [point, jobs, backups] = await Promise.all([api.drillRecovery(), api.recoveries(), api.segments()]);
  const evidence = point.published ? await api.drillEvidence() : null;
  const latest = point.latest_job;
  const notice = latest && latest.status === "failed" && (!point.published || latest.id > point.recovery_point.job_id)
    ? el("p", {class: "notice", role: "alert"},
        `最近一次恢复（#${latest.id}，时点 ${time(latest.target_at)}）未通过核验：${latest.failure}。`,
        point.published ? "当前展示上次核验通过的副本。" : "演练区尚未发布过核验通过的副本。")
    : null;

  const jobsSection = section("恢复任务", jobs.length ? jobsTable(jobs) : empty("还没有恢复任务。"));
  if (jobs.some(job => ACTIVE.has(job.status))) {
    poll(async () => {
      const fresh = await api.recoveries();
      if (signal.aborted) return false;
      jobsSection.replaceChildren(el("h2", {}, "恢复任务"), jobsTable(fresh));
      const active = fresh.some(job => ACTIVE.has(job.status));
      if (!active) window.dispatchEvent(new Event("hashchange"));
      return active;
    }, signal);
  }

  const sealButton = operator ? el("button", {type: "button", onclick: async event => {
    event.target.disabled = true;
    try {
      await api.sealSegment();
      window.dispatchEvent(new Event("hashchange"));
    } catch (error) {
      event.target.disabled = false;
      event.target.after(el("p", {role: "alert", class: "feedback"}, error.message));
    }
  }}, "封存新备份段") : null;

  return el("div", {class: "page"},
    pageHeading(config.modules[4], "误删资料后，选择备份覆盖内的时点恢复证据；核验通过才开放查询，演练区只读。"),
    notice,
    section("备份段",
      backups.segments.length ? table(["编号", "变更范围", "条目", "链式摘要", "封存"],
        backups.segments.map(segment => [segment.id, `${segment.first_seq}–${segment.last_seq}`, segment.entries,
          short(segment.digest), `${segment.sealed_by} · ${time(segment.sealed_at)}`]), "备份段") :
        empty("还没有备份段。"),
      el("p", {class: "empty"}, `变更日志共 ${backups.journal.entries} 条，其中 ${backups.journal.pending} 条待封存。封存不锁定现场，接单与签核照常。`),
      sealButton),
    operator ? section("选择时点恢复", recoveryForm(backups.journal)) : null,
    jobsSection,
    ...(evidence ? evidenceSections(evidence) : [section("演练区证据（只读）",
      empty("核验通过前，演练区证据不开放查询。"))]));
}
