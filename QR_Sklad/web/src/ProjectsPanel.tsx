import { FormEvent, useCallback, useEffect, useState } from "react";
import {
  ApiError, ProjectSummary, ProjectDetail, PlanDetail, BomDetail,
  getProjects, getProjectDetail, createProject, createProjectPlan, getProjectPlan,
  addProjectPlanItem, submitProjectPlan, reviewProjectPlan, approveProjectPlan,
  createBomVersion, getBomVersion, addBomLine, submitBomVersion, reviewBomVersion, approveBomVersion
} from "./api";

type Props = { token: string; permissions: string[] };
const labels: Record<string, string> = {
  draft: "Черновик", submitted: "На рассмотрении", technical_reviewed: "Техпроверка пройдена",
  approved: "Утверждена", rejected: "Отклонена", archived: "Архив"
};

export default function ProjectsPanel({ token, permissions }: Props) {
  const [projects, setProjects] = useState<ProjectSummary[]>([]);
  const [selectedId, setSelectedId] = useState("");
  const [detail, setDetail] = useState<ProjectDetail | null>(null);
  const [plan, setPlan] = useState<PlanDetail | null>(null);
  const [bom, setBom] = useState<BomDetail | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [projectCode, setProjectCode] = useState("");
  const [projectName, setProjectName] = useState("");
  const [projectDescription, setProjectDescription] = useState("");
  const [planTitle, setPlanTitle] = useState("");
  const [planSummary, setPlanSummary] = useState("");
  const [planLineTitle, setPlanLineTitle] = useState("");
  const [planStage, setPlanStage] = useState("preparation");
  const [planDescription, setPlanDescription] = useState("");
  const [planStart, setPlanStart] = useState("");
  const [planFinish, setPlanFinish] = useState("");
  const [bomTitle, setBomTitle] = useState("");
  const [bomPlanId, setBomPlanId] = useState("");
  const [productId, setProductId] = useState("");
  const [bomQuantity, setBomQuantity] = useState("");
  const [bomStage, setBomStage] = useState("");
  const [bomNotes, setBomNotes] = useState("");
  const [reviewNotes, setReviewNotes] = useState("");

  const canPreparePlan = permissions.includes("project.plan.prepare");
  const canReviewPlan = permissions.includes("project.plan.review");
  const canApprovePlan = permissions.includes("project.plan.approve");
  const canPrepareBom = permissions.includes("project.bom.prepare");
  const canReviewBom = permissions.includes("project.bom.review");
  const canApproveBom = permissions.includes("project.bom.approve");
  const canRead = permissions.includes("project.read");

  const refreshProjects = useCallback(async () => {
    if (!canRead) return;
    const result = await getProjects(token);
    setProjects(result.items);
    if (selectedId && !result.items.some((item) => item.id === selectedId)) {
      setSelectedId("");
      setDetail(null);
    }
  }, [token, canRead, selectedId]);

  const refreshDetail = useCallback(async (id: string) => {
    const result = await getProjectDetail(token, id);
    setDetail(result);
  }, [token]);

  useEffect(() => {
    void refreshProjects().catch((reason) => setError(reason instanceof Error ? reason.message : "Не удалось загрузить проекты."));
  }, [refreshProjects]);

  async function run(action: () => Promise<unknown>, success: string) {
    setBusy(true); setError(""); setMessage("");
    try {
      await action();
      setMessage(success);
      await refreshProjects();
      if (selectedId) await refreshDetail(selectedId);
    } catch (reason) {
      if (reason instanceof ApiError && reason.status === 401) setError("Сеанс завершён. Войдите снова.");
      else setError(reason instanceof Error ? reason.message : "Операция не выполнена.");
    } finally { setBusy(false); }
  }

  async function selectProject(id: string) {
    setSelectedId(id); setPlan(null); setBom(null); setError(""); setMessage("");
    try { await refreshDetail(id); }
    catch (reason) { setError(reason instanceof Error ? reason.message : "Не удалось открыть проект."); }
  }

  async function submitProject(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    await run(async () => {
      const result = await createProject(token, projectCode.trim(), projectName.trim(), projectDescription.trim());
      setProjectCode(""); setProjectName(""); setProjectDescription("");
      const id = String(result.result.project_id ?? "");
      await refreshProjects();
      if (id) { setSelectedId(id); await refreshDetail(id); }
    }, "Проект создан.");
  }

  async function submitPlan(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!selectedId) return;
    await run(async () => {
      const result = await createProjectPlan(token, selectedId, planTitle.trim(), planSummary.trim());
      setPlanTitle(""); setPlanSummary("");
      const id = String(result.result.plan_version_id ?? "");
      if (id) setPlan(await getProjectPlan(token, id));
    }, "Версия плана создана.");
  }

  async function submitPlanItem(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!plan) return;
    await run(async () => {
      await addProjectPlanItem(token, plan.plan_version.id, {
        line_no: plan.items.length + 1, sequence_no: plan.items.length + 1,
        stage_key: planStage.trim(), title: planLineTitle.trim(), description: planDescription.trim(),
        planned_start: planStart || null, planned_finish: planFinish || null
      });
      setPlanLineTitle(""); setPlanDescription(""); setPlanStart(""); setPlanFinish("");
      setPlan(await getProjectPlan(token, plan.plan_version.id));
    }, "Этап добавлен в план.");
  }

  async function submitBom(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!selectedId || !bomPlanId) return;
    await run(async () => {
      const result = await createBomVersion(token, selectedId, bomPlanId, bomTitle.trim());
      setBomTitle("");
      const id = String(result.result.bom_version_id ?? "");
      if (id) setBom(await getBomVersion(token, id));
    }, "Версия BOM создана.");
  }

  async function submitBomLine(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!bom) return;
    await run(async () => {
      await addBomLine(token, bom.bom_version.id, {
        line_no: bom.lines.length + 1, product_id: productId.trim(),
        stage_key: bomStage.trim() || null, required_quantity: bomQuantity.replace(",", "."),
        notes: bomNotes.trim()
      });
      setProductId(""); setBomQuantity(""); setBomStage(""); setBomNotes("");
      setBom(await getBomVersion(token, bom.bom_version.id));
    }, "Позиция добавлена в BOM.");
  }

  async function refreshPlan(id: string) { setPlan(await getProjectPlan(token, id)); }
  async function refreshBom(id: string) { setBom(await getBomVersion(token, id)); }

  return <section className="panel operation-panel" aria-label="Проекты и спецификации">
    <div className="panel-heading">
      <strong>Проекты, планы и BOM</strong>
      <button className="quiet-button" type="button" disabled={busy} onClick={() => void refreshProjects()}>Обновить</button>
    </div>
    <p className="footnote">Доступность действий определяется правами проекта. Изменения версий выполняются с серверной проверкой и ключом идемпотентности.</p>
    {message && <p className="success banner" role="status">{message}</p>}
    {error && <p className="error banner" role="alert">{error}</p>}

    {canPreparePlan && <form className="operation-form" onSubmit={submitProject}>
      <strong>Создать проект</strong>
      <label>Код проекта<input value={projectCode} onChange={(e) => setProjectCode(e.target.value)} required maxLength={80} /></label>
      <label>Название<input value={projectName} onChange={(e) => setProjectName(e.target.value)} required maxLength={240} /></label>
      <label>Описание<input value={projectDescription} onChange={(e) => setProjectDescription(e.target.value)} maxLength={2000} /></label>
      <button className="primary-button" disabled={busy}>Создать проект</button>
    </form>}

    <div className="table-scroll"><table>
      <thead><tr><th>Код</th><th>Проект</th><th>Статус</th><th>Планы</th><th>BOM</th><th></th></tr></thead>
      <tbody>{projects.map((item) => <tr key={item.id}>
        <td>{item.project_code}</td><td>{item.name}</td><td>{labels[item.status] ?? item.status}</td>
        <td>{item.plan_version_count}</td><td>{item.bom_version_count}</td>
        <td><button className="quiet-button" type="button" onClick={() => void selectProject(item.id)}>Открыть</button></td>
      </tr>)}</tbody>
    </table></div>
    {!projects.length && <p className="empty-state">Проектов пока нет или нет права project.read.</p>}

    {detail && <div className="detail-block">
      <div className="panel-heading"><strong>{detail.project.project_code} · {detail.project.name}</strong><span>{labels[detail.project.status] ?? detail.project.status}</span></div>
      {detail.project.description && <p className="muted">{detail.project.description}</p>}

      <div className="detail-block">
        <strong>Версии плана</strong>
        {detail.plan_versions.map((item) => <div className="count-row" key={item.id}>
          <div><strong>План v{item.version_no} · {item.title}</strong><span className="subline">{labels[item.status] ?? item.status}</span></div>
          <div className="inline-actions">
            <button className="quiet-button" type="button" onClick={() => void refreshPlan(item.id).catch((e) => setError(e.message))}>Открыть</button>
            {item.status === "draft" && canPreparePlan && <button className="secondary-button" disabled={busy} onClick={() => void run(() => submitProjectPlan(token, item.id), "План отправлен на проверку.")}>Отправить</button>}
            {item.status === "submitted" && canReviewPlan && <><button className="secondary-button" disabled={busy} onClick={() => void run(() => reviewProjectPlan(token, item.id, true, reviewNotes), "Техническая проверка плана пройдена.")}>Принять</button><button className="quiet-button" disabled={busy} onClick={() => void run(() => reviewProjectPlan(token, item.id, false, reviewNotes), "План отклонён технической проверкой.")}>Отклонить</button></>}
            {item.status === "technical_reviewed" && canApprovePlan && <button className="secondary-button" disabled={busy} onClick={() => void run(() => approveProjectPlan(token, item.id), "План утверждён.")}>Утвердить</button>}
          </div>
        </div>)}
        {canPreparePlan && <form className="operation-form" onSubmit={submitPlan}>
          <label>Название новой версии плана<input value={planTitle} onChange={(e) => setPlanTitle(e.target.value)} required maxLength={240} /></label>
          <label>Краткое содержание<input value={planSummary} onChange={(e) => setPlanSummary(e.target.value)} maxLength={2000} /></label>
          <button className="secondary-button" disabled={busy}>Создать версию плана</button>
        </form>}
      </div>

      <div className="detail-block">
        <strong>Версии BOM</strong>
        {detail.bom_versions.map((item) => <div className="count-row" key={item.id}>
          <div><strong>BOM v{item.version_no} · {item.title}</strong><span className="subline">{labels[item.status] ?? item.status}</span></div>
          <div className="inline-actions">
            <button className="quiet-button" type="button" onClick={() => void refreshBom(item.id).catch((e) => setError(e.message))}>Открыть</button>
            {item.status === "draft" && canPrepareBom && <button className="secondary-button" disabled={busy} onClick={() => void run(() => submitBomVersion(token, item.id), "BOM отправлена на проверку.")}>Отправить</button>}
            {item.status === "submitted" && canReviewBom && <><button className="secondary-button" disabled={busy} onClick={() => void run(() => reviewBomVersion(token, item.id, true, reviewNotes), "Техническая проверка BOM пройдена.")}>Принять</button><button className="quiet-button" disabled={busy} onClick={() => void run(() => reviewBomVersion(token, item.id, false, reviewNotes), "BOM отклонена технической проверкой.")}>Отклонить</button></>}
            {item.status === "technical_reviewed" && canApproveBom && <button className="secondary-button" disabled={busy} onClick={() => void run(() => approveBomVersion(token, item.id), "BOM утверждена.")}>Утвердить</button>}
          </div>
        </div>)}
        {canPrepareBom && <form className="operation-form" onSubmit={submitBom}>
          <label>Основа — версия плана<select value={bomPlanId} onChange={(e) => setBomPlanId(e.target.value)} required>
            <option value="">Выберите план</option>
            {detail.plan_versions.map((item) => <option key={item.id} value={item.id}>План v{item.version_no} · {item.title} · {labels[item.status] ?? item.status}</option>)}
          </select></label>
          <label>Название BOM<input value={bomTitle} onChange={(e) => setBomTitle(e.target.value)} required maxLength={240} /></label>
          <button className="secondary-button" disabled={busy}>Создать BOM</button>
        </form>}
      </div>
    </div>}

    {plan && <div className="detail-block">
      <div className="panel-heading"><strong>План v{plan.plan_version.version_no} · {plan.plan_version.title}</strong><button className="quiet-button" type="button" onClick={() => setPlan(null)}>Закрыть</button></div>
      <p className="subline">{labels[plan.plan_version.status] ?? plan.plan_version.status} · {plan.items.length} этапов</p>
      {plan.items.map((item) => <div className="count-row" key={item.id}>
        <div><strong>{item.line_no}. {item.title}</strong><span className="subline">{item.stage_key} · {item.description}</span></div>
        <span>{item.planned_start ?? "—"} → {item.planned_finish ?? "—"}</span>
      </div>)}
      {plan.plan_version.status === "draft" && canPreparePlan && <form className="operation-form" onSubmit={submitPlanItem}>
        <strong>Добавить этап</strong>
        <label>Название этапа<input value={planLineTitle} onChange={(e) => setPlanLineTitle(e.target.value)} required maxLength={240} /></label>
        <label>Ключ этапа<input value={planStage} onChange={(e) => setPlanStage(e.target.value)} required maxLength={80} /></label>
        <label>Описание<input value={planDescription} onChange={(e) => setPlanDescription(e.target.value)} maxLength={2000} /></label>
        <label>Начало<input type="date" value={planStart} onChange={(e) => setPlanStart(e.target.value)} /></label>
        <label>Окончание<input type="date" value={planFinish} onChange={(e) => setPlanFinish(e.target.value)} /></label>
        <button className="secondary-button" disabled={busy}>Добавить этап</button>
      </form>}
    </div>}

    {bom && <div className="detail-block">
      <div className="panel-heading"><strong>BOM v{bom.bom_version.version_no} · {bom.bom_version.title}</strong><button className="quiet-button" type="button" onClick={() => setBom(null)}>Закрыть</button></div>
      <p className="subline">{labels[bom.bom_version.status] ?? bom.bom_version.status} · {bom.lines.length} позиций</p>
      <div className="table-scroll"><table><thead><tr><th>№</th><th>Код</th><th>Материал</th><th>Этап</th><th>Количество</th><th>Ед.</th></tr></thead>
        <tbody>{bom.lines.map((line) => <tr key={line.id}><td>{line.line_no}</td><td>{line.internal_code ?? "—"}</td><td>{line.product}</td><td>{line.stage_key ?? "—"}</td><td>{line.required_quantity}</td><td>{line.base_unit}</td></tr>)}</tbody>
      </table></div>
      {bom.bom_version.status === "draft" && canPrepareBom && <form className="operation-form" onSubmit={submitBomLine}>
        <strong>Добавить позицию BOM</strong>
        <label>ID товара (UUID из учётной системы)<input value={productId} onChange={(e) => setProductId(e.target.value)} required pattern="[0-9a-fA-F-]{36}" placeholder="xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx" /></label>
        <label>Количество<input inputMode="decimal" value={bomQuantity} onChange={(e) => setBomQuantity(e.target.value)} required pattern="[0-9]+([.,][0-9]{1,6})?" /></label>
        <label>Ключ этапа<input value={bomStage} onChange={(e) => setBomStage(e.target.value)} maxLength={80} /></label>
        <label>Примечание<input value={bomNotes} onChange={(e) => setBomNotes(e.target.value)} maxLength={1000} /></label>
        <button className="secondary-button" disabled={busy}>Добавить позицию</button>
      </form>}
    </div>}

    {(canReviewPlan || canReviewBom) && <label className="operation-form">Комментарий технической проверки<input value={reviewNotes} onChange={(e) => setReviewNotes(e.target.value)} maxLength={2000} /></label>}
    <p className="footnote">Добавление позиции BOM требует UUID существующего товара: каталог товаров в текущем web API ещё не предоставляет поиск. Не вводите случайные идентификаторы.</p>
  </section>;
}
