import { FormEvent, useEffect, useState } from "react";
import {
  ApiError, CustodyDetail, CustodySummary, ReservationDetail, ReservationSummary, TransferDetail, TransferSummary,
  applyReservationAction, cancelTransfer, createCustody, dispatchTransfer, getCustody, getCustodyDetail, getTransferDetail, getTransfers, receiveTransfer, reverseTransferLine,
  getReservationDetail, getReservations, returnCustodyLine, StockBalance, subtractDecimalStrings
} from "./api";

type SharedProps = { token: string; onRefreshStock: () => Promise<void> };

export function ReservationsPanel({ token, onRefreshStock }: SharedProps) {
  const [items, setItems] = useState<ReservationSummary[]>([]);
  const [selected, setSelected] = useState<ReservationDetail | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [quantities, setQuantities] = useState<Record<string, string>>({});
  async function refresh() {
    const result = await getReservations(token);
    setItems(result.items);
  }
  useEffect(() => { void refresh().catch((e) => setError(e instanceof Error ? e.message : "Не удалось загрузить резервы.")); }, [token]);
  async function open(id: string) {
    setError("");
    try { setSelected(await getReservationDetail(token, id)); }
    catch (e) { setError(e instanceof Error ? e.message : "Не удалось открыть резерв."); }
  }
  async function act(lineId: string, action: "release" | "fulfil") {
    if (!selected) return;
    const value = (quantities[lineId] || "").replace(",", ".");
    if (!value) return;
    setBusy(true); setError(""); setMessage("");
    try {
      await applyReservationAction(token, selected.reservation.id, lineId, value, action);
      setMessage(action === "release" ? "Резерв освобождён." : "Резерв исполнен.");
      await refresh();
      await onRefreshStock().catch(() => undefined);
      setSelected(await getReservationDetail(token, selected.reservation.id));
    } catch (e) {
      setError(e instanceof ApiError ? e.message : e instanceof Error ? e.message : "Операция не выполнена.");
    } finally { setBusy(false); }
  }
  return <section className="panel operation-panel">
    <div className="panel-heading"><strong>Резервы склада</strong><button className="quiet-button" onClick={() => void refresh()}>Обновить</button></div>
    {message && <p className="success banner" role="status">{message}</p>}
    {error && <p className="error banner" role="alert">{error}</p>}
    <div className="table-scroll"><table><thead><tr><th>Статус</th><th>Назначение</th><th>Количество</th><th>Осталось</th><th></th></tr></thead>
      <tbody>{items.map((item) => <tr key={item.id}>
        <td>{item.status}</td><td>{item.purpose_type}{item.purpose_ref ? " · " + item.purpose_ref : ""}</td>
        <td>{item.quantity}</td><td>{item.remaining_quantity}</td>
        <td><button className="quiet-button" onClick={() => void open(item.id)}>Открыть</button></td>
      </tr>)}</tbody>
    </table></div>
    {!items.length && <p className="empty-state">Резервов пока нет.</p>}
    {selected && <div className="detail-block">
      <div className="panel-heading"><strong>Резерв {selected.reservation.id.slice(0, 8)} · {selected.reservation.status}</strong></div>
      {selected.lines.map((line) => <div className="count-row" key={line.id}>
        <div><strong>{line.product}</strong><span className="subline">{line.location} · остаток резерва: {line.remaining_quantity}</span></div>
        <input aria-label={"Количество для действия: " + line.product} inputMode="decimal" value={quantities[line.id] ?? line.remaining_quantity} onChange={(e) => setQuantities((current) => ({...current, [line.id]: e.target.value}))} />
        <div className="inline-actions">
          <button className="secondary-button" disabled={busy || Number(line.remaining_quantity) <= 0} onClick={() => void act(line.id, "release")}>Освободить</button>
          <button className="secondary-button" disabled={busy || Number(line.remaining_quantity) <= 0} onClick={() => void act(line.id, "fulfil")}>Исполнить</button>
        </div>
      </div>)}
    </div>}
  </section>;
}

type CustodyProps = SharedProps & { stock: StockBalance[] };
export function CustodyPanel({ token, stock, onRefreshStock }: CustodyProps) {
  const [items, setItems] = useState<CustodySummary[]>([]);
  const [selected, setSelected] = useState<CustodyDetail | null>(null);
  const [balanceId, setBalanceId] = useState(stock.find((item) => item.quality_status === "good")?.id ?? stock[0]?.id ?? "");
  const [quantity, setQuantity] = useState("");
  const [recipientType, setRecipientType] = useState("employee");
  const [recipientRef, setRecipientRef] = useState("");
  const [purpose, setPurpose] = useState("production");
  const [purposeRef, setPurposeRef] = useState("");
  const [expectedAt, setExpectedAt] = useState("");
  const [returnQty, setReturnQty] = useState<Record<string, string>>({});
  const [conditions, setConditions] = useState<Record<string, "good" | "damaged" | "lost">>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const balance = stock.find((item) => item.id === balanceId);
  async function refresh() {
    const result = await getCustody(token);
    setItems(result.items);
  }
  useEffect(() => { void refresh().catch((e) => setError(e instanceof Error ? e.message : "Не удалось загрузить выдачи.")); }, [token]);
  useEffect(() => {
    const firstGood = stock.find((item) => item.quality_status === "good");
    const current = stock.find((item) => item.id === balanceId);
    if ((!current || current.quality_status !== "good") && firstGood) setBalanceId(firstGood.id);
  }, [stock, balanceId]);
  async function open(id: string) {
    setError("");
    try { setSelected(await getCustodyDetail(token, id)); }
    catch (e) { setError(e instanceof Error ? e.message : "Не удалось открыть выдачу."); }
  }
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!balance) return;
    setBusy(true); setError(""); setMessage("");
    try {
      await createCustody(token, {
        recipient_type: recipientType, recipient_ref: recipientRef.trim(),
        purpose_type: purpose, purpose_ref: purposeRef.trim() || null,
        expected_return_at: expectedAt ? new Date(expectedAt).toISOString() : null,
        lines: [{ product_id: balance.product_id, source_balance_id: balance.id, quantity: quantity.replace(",", ".") }]
      });
      setMessage("Выдача оформлена.");
      setQuantity("");
      await refresh();
      await onRefreshStock().catch(() => undefined);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : e instanceof Error ? e.message : "Не удалось оформить выдачу.");
    } finally { setBusy(false); }
  }
  async function returnLine(lineId: string) {
    if (!selected) return;
    const value = (returnQty[lineId] || "").replace(",", ".");
    if (!value) return;
    setBusy(true); setError(""); setMessage("");
    try {
      await returnCustodyLine(token, selected.custody.id, lineId, value, conditions[lineId] ?? "good");
      setMessage("Возврат записан.");
      await refresh();
      await onRefreshStock().catch(() => undefined);
      setSelected(await getCustodyDetail(token, selected.custody.id));
    } catch (e) {
      setError(e instanceof ApiError ? e.message : e instanceof Error ? e.message : "Не удалось записать возврат.");
    } finally { setBusy(false); }
  }
  return <div className="inventory-layout">
    <section className="panel operation-panel">
      <div className="panel-heading"><strong>Выдача под ответственность</strong><span>Перемещение в учёт подотчёта</span></div>
      <form className="operation-form" onSubmit={submit}>
        <label>Получатель — тип<select value={recipientType} onChange={(e) => setRecipientType(e.target.value)}>
          <option value="employee">Сотрудник</option><option value="team">Команда</option><option value="contractor">Подрядчик</option><option value="department">Подразделение</option><option value="other">Другое</option>
        </select></label>
        <label>Получатель — идентификатор / табельный номер<input value={recipientRef} onChange={(e) => setRecipientRef(e.target.value)} required maxLength={200} /></label>
        <label>Материал и место<select value={balanceId} onChange={(e) => setBalanceId(e.target.value)} required>
          {stock.filter((item) => item.quality_status === "good").map((item) => <option key={item.id} value={item.id}>{item.product} · {item.location} · {item.quality_status}</option>)}
        </select></label>
        <label>Количество<input inputMode="decimal" value={quantity} onChange={(e) => setQuantity(e.target.value)} required pattern="[0-9]+([.,][0-9]{1,6})?" /></label>
        <label>Цель выдачи<select value={purpose} onChange={(e) => setPurpose(e.target.value)}>
          <option value="production">Производство</option><option value="repair">Ремонт</option><option value="project">Проект</option><option value="other">Другое</option>
        </select></label>
        <label>Номер проекта / заказа<input value={purposeRef} onChange={(e) => setPurposeRef(e.target.value)} maxLength={200} /></label>
        <label>Плановый возврат<input type="datetime-local" value={expectedAt} onChange={(e) => setExpectedAt(e.target.value)} /></label>
        {!stock.some((item) => item.quality_status === "good") && <p className="footnote form-hint">Для выдачи нужен загруженный остаток с качеством «Годный» и правом stock.read.</p>}
        <button className="primary-button" disabled={busy || !balance || balance.quality_status !== "good" || !recipientRef.trim() || !quantity}>Оформить выдачу</button>
      </form>
    </section>
    <section className="panel operation-panel">
      <div className="panel-heading"><strong>Выданные материалы</strong><button className="quiet-button" onClick={() => void refresh()}>Обновить</button></div>
      <div className="table-scroll"><table><thead><tr><th>Получатель</th><th>Статус</th><th>Осталось</th><th>Возврат до</th><th></th></tr></thead>
        <tbody>{items.map((item) => <tr key={item.id}>
          <td>{item.recipient_ref}</td><td>{item.status}</td><td>{item.outstanding_quantity}</td>
          <td>{item.expected_return_at ? new Date(item.expected_return_at).toLocaleString("ru-RU") : "—"}</td>
          <td><button className="quiet-button" onClick={() => void open(item.id)}>Открыть</button></td>
        </tr>)}</tbody>
      </table></div>
      {!items.length && <p className="empty-state">Выдач пока нет.</p>}
    </section>
    {selected && <section className="panel operation-panel">
      <div className="panel-heading"><strong>Выдача {selected.custody.id.slice(0, 8)} · {selected.custody.status}</strong></div>
      {selected.lines.map((line) => {
        const outstanding = subtractDecimalStrings(line.quantity_handed_over, line.quantity_returned, line.quantity_damaged, line.quantity_lost);
        return <div className="count-row" key={line.id}>
          <div><strong>{line.product}</strong><span className="subline">Выдано {line.quantity_handed_over} · возвращено {line.quantity_returned} · осталось {outstanding}</span></div>
          <input aria-label={"Количество возврата: " + line.product} inputMode="decimal" value={returnQty[line.id] ?? String(outstanding)} onChange={(e) => setReturnQty((current) => ({...current, [line.id]: e.target.value}))} disabled={Number(outstanding) <= 0} />
          <div className="inline-actions">
            <select aria-label="Состояние возвращаемого материала" value={conditions[line.id] ?? "good"} onChange={(e) => setConditions((current) => ({...current, [line.id]: e.target.value as "good" | "damaged" | "lost"}))}>
              <option value="good">Годный</option><option value="damaged">Повреждён</option><option value="lost">Утерян</option>
            </select>
            <button className="secondary-button" disabled={busy || Number(outstanding) <= 0 || !(returnQty[line.id] ?? String(outstanding))} onClick={() => void returnLine(line.id)}>Записать</button>
          </div>
        </div>;
      })}
    </section>}
    {message && <p className="success banner" role="status">{message}</p>}
    {error && <p className="error banner" role="alert">{error}</p>}
  </div>;
}


const transferStatus: Record<string, string> = {
  draft: "Черновик", dispatched: "Отправлено", partially_received: "Принято частично",
  received: "Получено", cancelled: "Отменено"
};

export function TransfersPanel({ token, onRefreshStock }: SharedProps) {
  const [items, setItems] = useState<TransferSummary[]>([]);
  const [selected, setSelected] = useState<TransferDetail | null>(null);
  const [quantities, setQuantities] = useState<Record<string, string>>({});
  const [cancelReason, setCancelReason] = useState("");
  const [reverseReason, setReverseReason] = useState("");
  const [reverseQuantities, setReverseQuantities] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");

  async function refresh() {
    const result = await getTransfers(token);
    setItems(result.items);
  }
  useEffect(() => {
    void refresh().catch((e) => setError(e instanceof Error ? e.message : "Не удалось загрузить перемещения."));
  }, [token]);

  async function open(id: string) {
    setError("");
    try {
      const result = await getTransferDetail(token, id);
      setSelected(result);
      setQuantities(Object.fromEntries(result.lines.map((line) => [line.id, line.remaining_in_transit])));
      setReverseQuantities(Object.fromEntries(result.lines.map((line) => [line.id, line.available_to_reverse])));
    } catch (e) {
      setError(e instanceof Error ? e.message : "Не удалось открыть перемещение.");
    }
  }

  async function act(action: () => Promise<unknown>, success: string) {
    setBusy(true); setError(""); setMessage("");
    try {
      await action();
      setMessage(success);
      await refresh();
      if (selected) await open(selected.transfer.id);
      await onRefreshStock().catch(() => undefined);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : e instanceof Error ? e.message : "Операция не выполнена.");
    } finally { setBusy(false); }
  }

  function submitReceipt(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!selected) return;
    const receipts = selected.lines
      .map((line) => ({ line_id: line.id, quantity: (quantities[line.id] ?? "").replace(",", ".").trim() }))
      .filter((line) => line.quantity !== "" && Number(line.quantity) > 0);
    if (!receipts.length) {
      setError("Укажите количество хотя бы для одной строки.");
      return;
    }
    void act(() => receiveTransfer(token, selected.transfer.id, receipts), "Приёмка перемещения записана.");
  }

  return <section className="panel operation-panel">
    <div className="panel-heading"><strong>Перемещения между складами</strong><button className="quiet-button" onClick={() => void refresh()}>Обновить</button></div>
    {message && <p className="success banner" role="status">{message}</p>}
    {error && <p className="error banner" role="alert">{error}</p>}
    <div className="table-scroll"><table><thead><tr><th>Статус</th><th>Откуда</th><th>Куда</th><th>Отправлено</th><th>В пути</th><th></th></tr></thead>
      <tbody>{items.map((item) => <tr key={item.id}>
        <td>{transferStatus[item.status] ?? item.status}</td>
        <td title={item.source_location_id}>{item.source_location_id.slice(0, 8)}</td>
        <td title={item.destination_location_id}>{item.destination_location_id.slice(0, 8)}</td>
        <td>{item.dispatched_quantity}</td><td>{item.remaining_in_transit}</td>
        <td><button className="quiet-button" onClick={() => void open(item.id)}>Открыть</button></td>
      </tr>)}</tbody>
    </table></div>
    {!items.length && <p className="empty-state">Перемещений пока нет.</p>}
    {selected && <div className="detail-block">
      <div className="panel-heading"><strong>Перемещение {selected.transfer.id.slice(0, 8)} · {transferStatus[selected.transfer.status] ?? selected.transfer.status}</strong></div>
      <p className="footnote">Источник: {selected.transfer.source_location_id} · Получатель: {selected.transfer.destination_location_id}</p>
      {selected.lines.map((line) => <div className="count-row" key={line.id}>
        <div><strong>{line.product ?? ("Товар " + line.product_id.slice(0, 8))}</strong><span className="subline">План: {line.planned_quantity} · отправлено: {line.dispatched_quantity} · принято: {line.received_quantity} · в пути: {line.remaining_in_transit}</span></div>
        {selected.transfer.status === "dispatched" || selected.transfer.status === "partially_received" ? <input aria-label={"Количество приёмки: " + line.product_id} inputMode="decimal" pattern="[0-9]+([.,][0-9]{1,6})?" value={quantities[line.id] ?? ""} onChange={(event) => setQuantities((current) => ({ ...current, [line.id]: event.target.value }))} placeholder="Количество" /> : <span className="subline">—</span>}
        {Number(line.available_to_reverse) > 0 && <div className="inline-actions">
          <input aria-label={"Количество обратного перемещения: " + line.product_id} inputMode="decimal" pattern="[0-9]+([.,][0-9]{1,6})?" value={reverseQuantities[line.id] ?? ""} onChange={(event) => setReverseQuantities((current) => ({ ...current, [line.id]: event.target.value }))} placeholder="Обратно" />
          <button className="quiet-button" disabled={busy || !reverseReason.trim() || !(Number(reverseQuantities[line.id] ?? 0) > 0)} onClick={() => void act(() => reverseTransferLine(token, selected.transfer.id, line.id, (reverseQuantities[line.id] ?? "").replace(",", "."), reverseReason.trim()), "Обратное физическое перемещение записано.")}>Вернуть отправителю</button>
        </div>}
      </div>)}
      {selected.lines.some((line) => Number(line.available_to_reverse) > 0) && <input aria-label="Причина обратного перемещения" value={reverseReason} onChange={(event) => setReverseReason(event.target.value)} placeholder="Причина обратного перемещения" />}
      {(selected.transfer.status === "dispatched" || selected.transfer.status === "partially_received") && <form onSubmit={submitReceipt}>
        <button className="primary-button" disabled={busy || !selected.lines.some((line) => Number(quantities[line.id] ?? 0) > 0)}>Принять указанное количество</button>
      </form>}
      {selected.transfer.status === "draft" && <div className="inline-actions">
        <button className="primary-button" disabled={busy} onClick={() => void act(() => dispatchTransfer(token, selected.transfer.id), "Перемещение отправлено. Товар переведён в транзит.")}>Отправить</button>
        <input aria-label="Причина отмены перемещения" value={cancelReason} onChange={(event) => setCancelReason(event.target.value)} placeholder="Причина отмены" />
        <button className="quiet-button" disabled={busy || !cancelReason.trim()} onClick={() => void act(() => cancelTransfer(token, selected.transfer.id, cancelReason.trim()), "Черновик перемещения отменён.")}>Отменить черновик</button>
      </div>}
      <p className="footnote form-hint">Доступное количество, допустимые статусы, транзитный остаток и права проверяет сервер в транзакции. Приёмка может быть частичной.</p>
    </div>}
  </section>;
}
