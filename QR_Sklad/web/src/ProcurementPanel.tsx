import { FormEvent, useCallback, useEffect, useState } from "react";
import {
  ApiError, PurchaseRequestDetail, PurchaseRequestSummary, PurchaseOrderSummary, PurchaseOrderDetail,
  PurchaseClaimSummary, SupplierSummary, StockBalance, addPurchaseRequestLine, approvePurchaseOrder,
  createPurchaseOrder, createPurchaseRequest, createSupplier, getPurchaseClaims, getPurchaseOrderDetail,
  getPurchaseOrders, getPurchaseRequestDetail, getPurchaseRequests, getSuppliers, recordPurchaseReceipt,
  resolvePurchaseClaim, reviewPurchaseRequest, submitPurchaseRequest
} from "./api";

type Props = { token: string; permissions: string[]; stock: StockBalance[] };
type ReceiptDraft = { received: string; accepted: string; location_id: string; lot_id: string; reason: string; section_code: string };
const requestStatus: Record<string, string> = {
  draft: "Черновик", submitted: "На согласовании", approved: "Согласована",
  rejected: "Отклонена", cancelled: "Отменена"
};
const orderStatus: Record<string, string> = {
  draft: "Черновик", approved: "Утверждён", partially_received: "Частично получен",
  received: "Получен", closed: "Закрыт", cancelled: "Отменён"
};
const claimStatus: Record<string, string> = { open: "Открыта", investigating: "Проверяется", resolved: "Решена", closed: "Закрыта" };

export default function ProcurementPanel({ token, permissions, stock }: Props) {
  const [requests, setRequests] = useState<PurchaseRequestSummary[]>([]);
  const [orders, setOrders] = useState<PurchaseOrderSummary[]>([]);
  const [suppliers, setSuppliers] = useState<SupplierSummary[]>([]);
  const [claims, setClaims] = useState<PurchaseClaimSummary[]>([]);
  const [detail, setDetail] = useState<PurchaseRequestDetail | null>(null);
  const [orderDetail, setOrderDetail] = useState<PurchaseOrderDetail | null>(null);
  const [selectedRequest, setSelectedRequest] = useState("");
  const [receiptCode, setReceiptCode] = useState("");
  const [receiptSource, setReceiptSource] = useState("");
  const [receiptDrafts, setReceiptDrafts] = useState<Record<string, ReceiptDraft>>({});
  const [claimNotes, setClaimNotes] = useState<Record<string, string>>({});
  const [selectedProduct, setSelectedProduct] = useState(stock[0]?.product_id ?? "");
  const [selectedSupplier, setSelectedSupplier] = useState("");
  const [quantity, setQuantity] = useState("");
  const [requestCode, setRequestCode] = useState("");
  const [requestTitle, setRequestTitle] = useState("");
  const [requestNotes, setRequestNotes] = useState("");
  const [supplierCode, setSupplierCode] = useState("");
  const [supplierName, setSupplierName] = useState("");
  const [supplierNotes, setSupplierNotes] = useState("");
  const [orderCode, setOrderCode] = useState("");
  const [reviewNotes, setReviewNotes] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");

  const canRequest = permissions.includes("procurement.request");
  const canApprove = permissions.includes("procurement.approve");
  const canOrder = permissions.includes("procurement.order");
  const canReceive = permissions.includes("procurement.receive");
  const canClaim = permissions.includes("procurement.claim");
  const canManageSupplier = permissions.includes("supplier.manage");
  const locations = Array.from(new Map(stock.map(s => [s.location_id, { id: s.location_id, label: s.location }])).values());

  const refresh = useCallback(async () => {
    const tasks: Promise<unknown>[] = [];
    if (canRequest || canApprove || canOrder) tasks.push(getPurchaseRequests(token).then(r => setRequests(r.items)));
    if (canOrder || canReceive) tasks.push(getPurchaseOrders(token).then(r => setOrders(r.items)));
    if (canManageSupplier || canOrder) tasks.push(getSuppliers(token).then(r => {
      const active = r.items.filter(s => s.is_active);
      setSuppliers(active);
      setSelectedSupplier(current => current || active[0]?.id || "");
    }));
    if (canClaim) tasks.push(getPurchaseClaims(token).then(r => setClaims(r.items)));
    await Promise.all(tasks);
  }, [token, canRequest, canApprove, canOrder, canReceive, canClaim, canManageSupplier]);

  useEffect(() => {
    void refresh().catch(reason => setError(reason instanceof Error ? reason.message : "Не удалось загрузить закупки."));
  }, [refresh]);

  async function run(action: () => Promise<unknown>, success: string) {
    setBusy(true); setError(""); setMessage("");
    try {
      await action();
      setMessage(success);
      await refresh();
      if (selectedRequest) {
        try { setDetail(await getPurchaseRequestDetail(token, selectedRequest)); } catch { setDetail(null); }
      }
      if (orderDetail) {
        try { setOrderDetail(await getPurchaseOrderDetail(token, orderDetail.purchase_order.id)); } catch { setOrderDetail(null); }
      }
    } catch (reason) {
      setError(reason instanceof ApiError && reason.status === 401
        ? "Сеанс завершён. Войдите снова."
        : reason instanceof Error ? reason.message : "Операция не выполнена.");
    } finally { setBusy(false); }
  }

  async function openRequest(id: string) {
    setSelectedRequest(id); setDetail(null); setOrderDetail(null); setError("");
    try { setDetail(await getPurchaseRequestDetail(token, id)); }
    catch (reason) { setError(reason instanceof Error ? reason.message : "Не удалось открыть заявку."); }
  }
  async function openOrder(id: string) {
    setOrderDetail(null); setDetail(null); setError("");
    try {
      const result = await getPurchaseOrderDetail(token, id);
      setOrderDetail(result);
      setReceiptDrafts(Object.fromEntries(result.lines.map(line => [line.id, {
        received: "", accepted: "", location_id: locations[0]?.id ?? "", lot_id: "", reason: "", section_code: ""
      }])));
    } catch (reason) { setError(reason instanceof Error ? reason.message : "Не удалось открыть заказ."); }
  }

  async function submitNewRequest(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    await run(async () => {
      const result = await createPurchaseRequest(token, requestCode.trim(), requestTitle.trim(), requestNotes.trim());
      const id = String(result.result.purchase_request_id ?? "");
      setRequestCode(""); setRequestTitle(""); setRequestNotes("");
      await refresh();
      if (id) await openRequest(id);
    }, "Заявка создана.");
  }
  async function addLine(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!detail || !selectedProduct) return;
    await run(async () => {
      await addPurchaseRequestLine(token, detail.purchase_request.id, detail.lines.length + 1, selectedProduct, quantity.replace(",", "."), "");
      setQuantity("");
    }, "Позиция добавлена в заявку.");
  }
  async function addNewSupplier(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    await run(async () => {
      await createSupplier(token, supplierCode.trim(), supplierName.trim(), supplierNotes.trim());
      setSupplierCode(""); setSupplierName(""); setSupplierNotes("");
    }, "Поставщик добавлен.");
  }
  async function makeOrder(request: PurchaseRequestSummary) {
    if (!selectedSupplier || !orderCode.trim()) return;
    await run(async () => {
      await createPurchaseOrder(token, orderCode.trim(), request.id, selectedSupplier);
      setOrderCode("");
    }, "Заказ поставщику создан.");
  }
  function updateReceiptLine(id: string, field: keyof ReceiptDraft, value: string) {
    setReceiptDrafts(current => ({ ...current, [id]: { ...current[id], [field]: value } }));
  }
  async function submitReceipt(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!orderDetail) return;
    const lines = orderDetail.lines.map(line => {
      const draft = receiptDrafts[line.id];
      if (!draft?.received.trim()) return null;
      const received = draft.received.replace(",", ".").trim();
      const accepted = draft.accepted.replace(",", ".").trim();
      return {
        order_line_id: line.id, quantity_received: received, quantity_accepted: accepted,
        ...(Number(accepted) > 0 ? { location_id: draft.location_id } : {}),
        ...(Number(accepted) > 0 && draft.lot_id ? { lot_id: draft.lot_id } : {}),
        ...(draft.reason.trim() ? { discrepancy_reason: draft.reason.trim() } : {}),
        ...(draft.section_code.trim() ? { section_code: draft.section_code.trim() } : {})
      };
    }).filter((line): line is NonNullable<typeof line> => line !== null);
    if (!lines.length) { setError("Укажите фактически полученное количество хотя бы для одной строки."); return; }
    if (lines.some(line => !line.quantity_accepted || Number(line.quantity_accepted) < 0 ||
      Number(line.quantity_received) <= 0 || Number(line.quantity_accepted) > Number(line.quantity_received))) {
      setError("Проверьте количества: получено > 0, принято от 0 до полученного."); return;
    }
    if (lines.some(line => Number(line.quantity_accepted) > 0 && !line.location_id)) {
      setError("Для принятого количества выберите место хранения."); return;
    }
    if (lines.some(line => Number(line.quantity_accepted) !== Number(line.quantity_received) && !line.discrepancy_reason)) {
      setError("Для расхождения между полученным и принятым количеством укажите причину."); return;
    }
    await run(() => recordPurchaseReceipt(token, orderDetail.purchase_order.id, receiptCode.trim(), receiptSource.trim(), lines),
      "Приёмка заказа записана; принятая часть проведена в складские остатки.");
    setReceiptCode(""); setReceiptSource("");
  }

  return (
    <div className="inventory-layout">
      {message && <p className="success banner" role="status">{message}</p>}
      {error && <p className="error banner" role="alert">{error}</p>}

      {canRequest && <section className="panel operation-panel">
        <div className="panel-heading"><strong>Новая заявка на закупку</strong><span>Товары выбираются из доступных остатков</span></div>
        <form className="operation-form" onSubmit={submitNewRequest}>
          <label>Номер заявки<input value={requestCode} onChange={e => setRequestCode(e.target.value)} required maxLength={64} /></label>
          <label>Название<input value={requestTitle} onChange={e => setRequestTitle(e.target.value)} required maxLength={200} /></label>
          <label>Комментарий<input value={requestNotes} onChange={e => setRequestNotes(e.target.value)} maxLength={1000} /></label>
          <button className="primary-button" disabled={busy || !requestCode.trim() || !requestTitle.trim()}>Создать заявку</button>
        </form>
      </section>}

      {(canRequest || canApprove || canOrder) && <section className="panel operation-panel">
        <div className="panel-heading"><strong>Заявки на закупку</strong><button className="quiet-button" onClick={() => void refresh()}>Обновить</button></div>
        {requests.length ? <div className="table-scroll"><table><thead><tr><th>Номер</th><th>Заявка</th><th>Статус</th><th>Позиций</th><th></th></tr></thead>
          <tbody>{requests.map(r => <tr key={r.id}><td>{r.request_code}</td><td>{r.title}</td><td>{requestStatus[r.status] ?? r.status}</td><td>{r.line_count}</td>
            <td><button className="quiet-button" onClick={() => void openRequest(r.id)}>Открыть</button></td></tr>)}</tbody></table></div>
          : <p className="empty-state">Заявок пока нет.</p>}
      </section>}

      {detail && <section className="panel operation-panel">
        <div className="panel-heading"><strong>{detail.purchase_request.request_code} · {detail.purchase_request.title}</strong><span>{requestStatus[detail.purchase_request.status] ?? detail.purchase_request.status}</span></div>
        {detail.lines.length ? <div className="table-scroll"><table><thead><tr><th>Материал</th><th>Код</th><th>Количество</th></tr></thead>
          <tbody>{detail.lines.map(line => <tr key={line.id}><td>{line.product}</td><td>{line.internal_code || "—"}</td><td>{line.requested_quantity}</td></tr>)}</tbody></table></div>
          : <p className="empty-state">В заявке пока нет позиций.</p>}
        {canRequest && detail.purchase_request.status === "draft" && <>
          {!stock.length && <p className="footnote form-hint">Для добавления строк нужен stock.read и хотя бы один загруженный остаток. Каталог без остатков пока не подключён.</p>}
          <form className="operation-form" onSubmit={addLine}>
            <label>Материал<select value={selectedProduct} onChange={e => setSelectedProduct(e.target.value)} required>
              {Array.from(new Map(stock.map(s => [s.product_id, s])).values()).map(s => <option key={s.product_id} value={s.product_id}>{s.product} · {s.internal_code || "без кода"}</option>)}
            </select></label>
            <label>Запрашиваемое количество<input inputMode="decimal" value={quantity} onChange={e => setQuantity(e.target.value)} required pattern="[0-9]+([.,][0-9]{1,6})?" /></label>
            <button className="secondary-button" disabled={busy || !stock.length || !selectedProduct || !quantity}>Добавить позицию</button>
          </form>
          <button className="primary-button inventory-action" disabled={busy || !detail.lines.length} onClick={() => void run(() => submitPurchaseRequest(token, detail.purchase_request.id), "Заявка отправлена на согласование.")}>Отправить на согласование</button>
        </>}
        {canApprove && detail.purchase_request.status === "submitted" && <div className="operation-form">
          <label>Комментарий согласования<input value={reviewNotes} onChange={e => setReviewNotes(e.target.value)} maxLength={1000} /></label>
          <div className="action-row">
            <button className="primary-button" disabled={busy} onClick={() => void run(() => reviewPurchaseRequest(token, detail.purchase_request.id, true, reviewNotes), "Заявка согласована.")}>Согласовать</button>
            <button className="secondary-button" disabled={busy || !reviewNotes.trim()} onClick={() => void run(() => reviewPurchaseRequest(token, detail.purchase_request.id, false, reviewNotes), "Заявка отклонена.")}>Отклонить</button>
          </div>
        </div>}
        {canOrder && detail.purchase_request.status === "approved" && <div className="operation-form">
          <label>Поставщик<select value={selectedSupplier} onChange={e => setSelectedSupplier(e.target.value)} required>
            {suppliers.map(s => <option key={s.id} value={s.id}>{s.supplier_code} · {s.name}</option>)}
          </select></label>
          <label>Номер заказа<input value={orderCode} onChange={e => setOrderCode(e.target.value)} required maxLength={64} /></label>
          <button className="primary-button" disabled={busy || !selectedSupplier || !orderCode.trim()} onClick={() => void makeOrder(detail.purchase_request)}>Создать заказ поставщику</button>
        </div>}
      </section>}

      {canManageSupplier && <section className="panel operation-panel">
        <div className="panel-heading"><strong>Поставщики</strong><span>{suppliers.length} активных</span></div>
        <form className="operation-form" onSubmit={addNewSupplier}>
          <label>Код поставщика<input value={supplierCode} onChange={e => setSupplierCode(e.target.value)} required maxLength={64} /></label>
          <label>Название<input value={supplierName} onChange={e => setSupplierName(e.target.value)} required maxLength={200} /></label>
          <label>Примечание<input value={supplierNotes} onChange={e => setSupplierNotes(e.target.value)} maxLength={1000} /></label>
          <button className="secondary-button" disabled={busy || !supplierCode.trim() || !supplierName.trim()}>Добавить поставщика</button>
        </form>
        {suppliers.map(s => <p className="footnote" key={s.id}>{s.supplier_code} · {s.name}</p>)}
      </section>}

      {(canOrder || canReceive) && <section className="panel operation-panel">
        <div className="panel-heading"><strong>Заказы поставщикам</strong><span>{orders.length}</span></div>
        {orders.length ? <div className="table-scroll"><table><thead><tr><th>Заказ</th><th>Поставщик</th><th>Статус</th><th>Позиции</th><th>Получено</th><th></th></tr></thead>
          <tbody>{orders.map(o => <tr key={o.id}><td>{o.order_code}</td><td>{o.supplier}</td><td>{orderStatus[o.status] ?? o.status}</td><td>{o.line_count}</td><td>{o.received_quantity} / {o.ordered_quantity}</td>
            <td><button className="quiet-button" onClick={() => void openOrder(o.id)}>Открыть</button>{canOrder && o.status === "draft" && <button className="quiet-button" disabled={busy} onClick={() => void run(() => approvePurchaseOrder(token, o.id), "Заказ утверждён.")}>Утвердить</button>}</td>
          </tr>)}</tbody></table></div> : <p className="empty-state">Заказов пока нет.</p>}
      </section>}

      {orderDetail && <section className="panel operation-panel">
        <div className="panel-heading"><strong>Заказ {orderDetail.purchase_order.order_code} · {orderDetail.purchase_order.supplier}</strong><span>{orderStatus[orderDetail.purchase_order.status] ?? orderDetail.purchase_order.status}</span></div>
        <div className="table-scroll"><table><thead><tr><th>Материал</th><th>Заказано</th><th>Получено</th><th>Остаток</th></tr></thead>
          <tbody>{orderDetail.lines.map(line => <tr key={line.id}><td>{line.product} · {line.internal_code || "—"}</td><td>{line.ordered_quantity}</td><td>{line.received_quantity}</td><td>{line.outstanding_quantity}</td></tr>)}</tbody></table></div>
        {canReceive && ["approved", "partially_received"].includes(orderDetail.purchase_order.status) && <>
          {!locations.length && <p className="footnote">Для приёмки положительного количества требуется stock.read и доступное место хранения в остатках.</p>}
          <form className="operation-form" onSubmit={submitReceipt}>
            <label>Номер приёмки<input value={receiptCode} onChange={e => setReceiptCode(e.target.value)} required maxLength={64} /></label>
            <label>Накладная / источник<input value={receiptSource} onChange={e => setReceiptSource(e.target.value)} maxLength={200} /></label>
            {orderDetail.lines.filter(line => Number(line.outstanding_quantity) > 0).map(line => {
              const draft = receiptDrafts[line.id] ?? { received: "", accepted: "", location_id: locations[0]?.id ?? "", lot_id: "", reason: "", section_code: "" };
              return <fieldset className="operation-form" key={line.id}>
                <legend>{line.product} · остаток к приёмке {line.outstanding_quantity}</legend>
                <label>Фактически получено<input inputMode="decimal" value={draft.received} onChange={e => updateReceiptLine(line.id,"received",e.target.value)} placeholder="0" /></label>
                <label>Принято на склад<input inputMode="decimal" value={draft.accepted} onChange={e => updateReceiptLine(line.id,"accepted",e.target.value)} placeholder="0" /></label>
                <label>Место хранения<select value={draft.location_id} onChange={e => updateReceiptLine(line.id,"location_id",e.target.value)}>
                  <option value="">Не выбрано</option>{locations.map(l => <option key={l.id} value={l.id}>{l.label}</option>)}
                </select></label>
                <label>Партия<select value={draft.lot_id} onChange={e => updateReceiptLine(line.id,"lot_id",e.target.value)}>
                  <option value="">Без выбора партии</option>{Array.from(new Set(stock.filter(s => s.product_id === line.product_id && s.lot_id).map(s => s.lot_id as string))).map(lot => <option key={lot} value={lot}>{lot.slice(0, 8)}</option>)}
                </select></label>
                <label>Причина расхождения<input value={draft.reason} onChange={e => updateReceiptLine(line.id,"reason",e.target.value)} maxLength={1000} /></label>
                <label>Секция / ячейка<input value={draft.section_code} onChange={e => updateReceiptLine(line.id,"section_code",e.target.value)} maxLength={80} /></label>
              </fieldset>;
            })}
            <button className="primary-button" disabled={busy || !receiptCode.trim()}>Записать приёмку</button>
          </form>
        </>}
        {orderDetail.receipts.length > 0 && <div className="footnote">Приёмки: {orderDetail.receipts.map(r => r.receipt_code).join(", ")}</div>}
      </section>}

      {canClaim && <section className="panel operation-panel">
        <div className="panel-heading"><strong>Претензии поставщикам</strong><span>{claims.length}</span></div>
        {claims.length ? <div className="table-scroll"><table><thead><tr><th>Заказ</th><th>Поставщик</th><th>Расхождение</th><th>Статус</th><th>Решение</th></tr></thead>
          <tbody>{claims.map(c => <tr key={c.id}><td>{c.order_code}</td><td>{c.supplier}</td><td>{c.reason}</td><td>{claimStatus[c.status] ?? c.status}</td><td>
            {["open","investigating"].includes(c.status) ? <div className="operation-form">
              <input aria-label="Комментарий по претензии" value={claimNotes[c.id] ?? ""} onChange={e => setClaimNotes(current => ({ ...current, [c.id]: e.target.value }))} placeholder="Что сделано / решение" />
              <button className="quiet-button" disabled={busy} onClick={() => void run(() => resolvePurchaseClaim(token,c.id,"investigating",claimNotes[c.id] ?? ""), "Претензия переведена в проверку.")}>Проверка</button>
              <button className="quiet-button" disabled={busy || !(claimNotes[c.id] ?? "").trim()} onClick={() => void run(() => resolvePurchaseClaim(token,c.id,"resolved",claimNotes[c.id] ?? ""), "Претензия решена.")}>Решена</button>
              <button className="quiet-button" disabled={busy || !(claimNotes[c.id] ?? "").trim()} onClick={() => void run(() => resolvePurchaseClaim(token,c.id,"closed",claimNotes[c.id] ?? ""), "Претензия закрыта.")}>Закрыть</button>
            </div> : c.resolution_notes || "—"}
          </td></tr>)}</tbody></table></div> : <p className="empty-state">Претензий пока нет.</p>}
      </section>}
      <p className="footnote">Приёмка выполняется одной серверной идемпотентной командой: принятое количество создаёт складское событие, расхождение фиксируется и формирует претензию. Полноценный каталог новых товаров и мест хранения пока не включён.</p>
    </div>
  );
}
