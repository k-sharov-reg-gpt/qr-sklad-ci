import { FormEvent, useCallback, useEffect, useMemo, useState } from "react";
import { ReservationsPanel, CustodyPanel, TransfersPanel } from "./AdvancedOperations";
import ProcurementPanel from "./ProcurementPanel";
import {
  ApiError, InventoryDetail, InventorySession, StockBalance, subtractDecimalStrings,
  countInventoryLine, createReservation, createStockReceipt, getInventory,
  getInventoryDetail, postInventory, reviewInventory, startInventory
} from "./api";

type Props = {
  token: string;
  permissions: string[];
  stock: StockBalance[];
  onRefreshStock: () => Promise<void>;
};
type Mode = "receipt" | "reservation" | "reservations" | "inventory" | "custody" | "transfers" | "procurement";
const statusNames: Record<string, string> = {
  draft: "Черновик", in_progress: "В работе", counted: "Подсчитана",
  reviewed: "Проверена", posted: "Проведена", cancelled: "Отменена"
};

export default function Operations({ token, permissions, stock, onRefreshStock }: Props) {
  const [mode, setMode] = useState<Mode>(permissions.includes("stock.receive") ? "receipt" : permissions.includes("stock.reserve") ? "reservation" : permissions.includes("transfer.manage") ? "transfers" : permissions.some((permission) => ["inventory.count", "inventory.review", "inventory.post"].includes(permission)) ? "inventory" : permissions.some((permission) => permission.startsWith("procurement.") || permission === "supplier.manage") ? "procurement" : "custody");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [balanceId, setBalanceId] = useState(stock.find((item) => item.quality_status === "good")?.id ?? stock[0]?.id ?? "");
  const [quantity, setQuantity] = useState("");
  const [quality, setQuality] = useState("good");
  const [section, setSection] = useState("");
  const [purpose, setPurpose] = useState("production");
  const [purposeRef, setPurposeRef] = useState("");
  const [inventory, setInventory] = useState<InventorySession[]>([]);
  const [locationId, setLocationId] = useState("");
  const [notes, setNotes] = useState("");
  const [selectedSession, setSelectedSession] = useState("");
  const [detail, setDetail] = useState<InventoryDetail | null>(null);
  const [counts, setCounts] = useState<Record<string, string>>({});

  const canReceive = permissions.includes("stock.receive");
  const canReserve = permissions.includes("stock.reserve");
  const canCount = permissions.includes("inventory.count");
  const canReview = permissions.includes("inventory.review");
  const canPost = permissions.includes("inventory.post");
  const selectedBalance = stock.find((item) => item.id === balanceId);
  const locations = useMemo(
    () => Array.from(new Map(stock.map((item) => [item.location_id, item.location])).entries()),
    [stock]
  );

  const refreshInventory = useCallback(async () => {
    if (!(canCount || canReview || canPost)) return;
    const result = await getInventory(token);
    setInventory(result.items);
  }, [token, canCount, canReview, canPost]);

  useEffect(() => {
    void refreshInventory().catch((reason) => setError(reason instanceof Error ? reason.message : "Не удалось загрузить инвентаризации."));
  }, [refreshInventory]);

  useEffect(() => {
    if (!balanceId && stock[0]) setBalanceId(stock.find((item) => item.quality_status === "good")?.id ?? stock[0].id);
    if (mode === "reservation" && selectedBalance?.quality_status !== "good") {
      const firstGood = stock.find((item) => item.quality_status === "good");
      if (firstGood) setBalanceId(firstGood.id);
    }
    if (!locationId && locations[0]) setLocationId(locations[0][0]);
  }, [stock, locations, balanceId, locationId, mode, selectedBalance?.quality_status]);

  async function run(action: () => Promise<unknown>, success: string) {
    setBusy(true);
    setError("");
    setMessage("");
    try {
      await action();
      setMessage(success);
      await onRefreshStock().catch(() => undefined);
      await refreshInventory().catch(() => undefined);
    } catch (reason) {
      if (reason instanceof ApiError && reason.status === 401) {
        setError("Сеанс завершён. Выйдите и войдите снова.");
      } else {
        setError(reason instanceof Error ? reason.message : "Операция не выполнена.");
      }
    } finally {
      setBusy(false);
    }
  }

  async function submitReceipt(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!selectedBalance) return;
    await run(() => createStockReceipt(token, {
      product_id: selectedBalance.product_id,
      location_id: selectedBalance.location_id,
      lot_id: selectedBalance.lot_id,
      quantity: quantity.replace(",", "."),
      quality_status: quality,
      section_code: section.trim()
    }), "Приёмка записана. Остатки обновлены.");
  }

  async function submitReservation(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!selectedBalance) return;
    await run(() => createReservation(token, {
      stock_balance_id: selectedBalance.id,
      quantity: quantity.replace(",", "."),
      purpose_type: purpose,
      purpose_ref: purposeRef.trim() || null
    }), "Резерв создан.");
  }

  async function submitInventory(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    await run(async () => {
      const result = await startInventory(token, locationId, notes.trim());
      const id = String(result.result.session_id ?? "");
      await refreshInventory();
      if (id) {
        setSelectedSession(id);
        setDetail(await getInventoryDetail(token, id));
      }
    }, "Инвентаризация запущена.");
  }

  async function openInventory(id: string) {
    setSelectedSession(id);
    setDetail(null);
    setError("");
    try {
      setDetail(await getInventoryDetail(token, id));
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Не удалось открыть инвентаризацию.");
    }
  }

  const activeSession = inventory.find((item) => item.id === selectedSession);

  return (
    <section className="operations">
      <nav className="view-tabs operation-tabs" aria-label="Складские операции">
        {canReceive && <button className={mode === "receipt" ? "view-tab selected" : "view-tab"} onClick={() => setMode("receipt")}>Приёмка</button>}
        {canReserve && <button className={mode === "reservation" ? "view-tab selected" : "view-tab"} onClick={() => setMode("reservation")}>Резерв</button>}
        {canReserve && <button className={mode === "reservations" ? "view-tab selected" : "view-tab"} onClick={() => setMode("reservations")}>Резервы</button>}
        {(canCount || canReview || canPost) && <button className={mode === "inventory" ? "view-tab selected" : "view-tab"} onClick={() => setMode("inventory")}>Инвентаризация</button>}
        {permissions.includes("custody.manage") && <button className={mode === "custody" ? "view-tab selected" : "view-tab"} onClick={() => setMode("custody")}>Подотчёт</button>}
        {permissions.includes("transfer.manage") && <button className={mode === "transfers" ? "view-tab selected" : "view-tab"} onClick={() => setMode("transfers")}>Перемещения</button>}
        {permissions.some((permission) => permission.startsWith("procurement.") || permission === "supplier.manage") && <button className={mode === "procurement" ? "view-tab selected" : "view-tab"} onClick={() => setMode("procurement")}>Закупки</button>}
      </nav>

      {message && <p className="success banner" role="status">{message}</p>}
      {error && <p className="error banner" role="alert">{error}</p>}

      {mode === "receipt" && canReceive && (
        <section className="panel operation-panel">
          <div className="panel-heading"><strong>Приёмка материала</strong><span>Создаёт складское событие</span></div>
          <form className="operation-form" onSubmit={submitReceipt}>
            <label>Материал и место хранения
              <select value={balanceId} onChange={(event) => setBalanceId(event.target.value)} required>
                {stock.map((item) => <option key={item.id} value={item.id}>{item.product} · {item.location} · {item.internal_code || item.id.slice(0, 8)}</option>)}
              </select>
            </label>
            <label>Количество
              <input inputMode="decimal" value={quantity} onChange={(event) => setQuantity(event.target.value)} required pattern="[0-9]+([.,][0-9]{1,6})?" />
            </label>
            <label>Качество
              <select value={quality} onChange={(event) => setQuality(event.target.value)}>
                <option value="good">Годный</option><option value="inspection">На проверке</option><option value="quarantine">Карантин</option><option value="defective">Брак</option><option value="incomplete">Некомплект</option>
              </select>
            </label>
            <label>Секция / ячейка
              <input value={section} onChange={(event) => setSection(event.target.value)} maxLength={100} />
            </label>
            <p className="footnote form-hint">Выбор ограничен материалами и местами, уже присутствующими в загруженных остатках. Новые карточки материалов, новые места и партии пока не создаются здесь.</p>
            <button className="primary-button" disabled={busy || !selectedBalance || !quantity}>Записать приёмку</button>
          </form>
        </section>
      )}

      {mode === "reservation" && canReserve && (
        <section className="panel operation-panel">
          <div className="panel-heading"><strong>Резервирование остатка</strong><span>Только годный материал</span></div>
          <form className="operation-form" onSubmit={submitReservation}>
            <label>Остаток
              <select value={balanceId} onChange={(event) => setBalanceId(event.target.value)} required>
                {stock.filter((item) => item.quality_status === "good").map((item) => (
                  <option key={item.id} value={item.id}>{item.product} · {item.location} · свободно {subtractDecimalStrings(item.quantity, item.reserved_quantity)} {item.unit}</option>
                ))}
              </select>
            </label>
            <label>Количество
              <input inputMode="decimal" value={quantity} onChange={(event) => setQuantity(event.target.value)} required pattern="[0-9]+([.,][0-9]{1,6})?" />
            </label>
            <label>Назначение
              <select value={purpose} onChange={(event) => setPurpose(event.target.value)}>
                <option value="sale">Продажа</option><option value="order">Заказ</option><option value="project">Проект</option><option value="machine">Оборудование</option><option value="production">Производство</option><option value="other">Другое</option>
              </select>
            </label>
            <label>Номер заказа / проекта
              <input value={purposeRef} onChange={(event) => setPurposeRef(event.target.value)} maxLength={200} />
            </label>
            <button className="primary-button" disabled={busy || !selectedBalance || !quantity}>Создать резерв</button>
          </form>
        </section>
      )}

      {mode === "reservations" && canReserve && <ReservationsPanel token={token} onRefreshStock={onRefreshStock} />}
      {mode === "custody" && permissions.includes("custody.manage") && <CustodyPanel token={token} stock={stock} onRefreshStock={onRefreshStock} />}
      {mode === "transfers" && permissions.includes("transfer.manage") && <TransfersPanel token={token} onRefreshStock={onRefreshStock} />}
      {mode === "procurement" && permissions.some((permission) => permission.startsWith("procurement.") || permission === "supplier.manage") && <ProcurementPanel token={token} permissions={permissions} stock={stock} />}

      {mode === "inventory" && (canCount || canReview || canPost) && (
        <div className="inventory-layout">
          {canCount && (
            <section className="panel operation-panel">
              <div className="panel-heading"><strong>Начать инвентаризацию</strong><span>Снимок выбранного места</span></div>
              <form className="operation-form" onSubmit={submitInventory}>
                <label>Место хранения
                  <select value={locationId} onChange={(event) => setLocationId(event.target.value)} required>
                    {locations.map(([id, name]) => <option key={id} value={id}>{name}</option>)}
                  </select>
                </label>
                <label>Примечание
                  <input value={notes} onChange={(event) => setNotes(event.target.value)} maxLength={1000} />
                </label>
                <button className="primary-button" disabled={busy || !locationId}>Начать пересчёт</button>
              </form>
            </section>
          )}

          <section className="panel operation-panel">
            <div className="panel-heading"><strong>Список инвентаризаций</strong><button className="quiet-button" onClick={() => void refreshInventory()}>Обновить</button></div>
            <div className="table-scroll">
              <table><thead><tr><th>Статус</th><th>Начата</th><th>Строк</th><th>Не посчитано</th><th></th></tr></thead>
                <tbody>{inventory.map((item) => (
                  <tr key={item.id}>
                    <td>{statusNames[item.status] ?? item.status}</td>
                    <td>{new Date(item.started_at).toLocaleString("ru-RU")}</td>
                    <td>{item.line_count}</td><td>{item.uncounted_line_count}</td>
                    <td><button className="quiet-button" onClick={() => void openInventory(item.id)}>Открыть</button></td>
                  </tr>
                ))}</tbody>
              </table>
            </div>
            {!inventory.length && <p className="empty-state">Инвентаризаций пока нет.</p>}
          </section>

          {detail && (
            <section className="panel operation-panel">
              <div className="panel-heading"><strong>Пересчёт: {statusNames[detail.session.status] ?? detail.session.status}</strong><span>{detail.lines.length} строк</span></div>
              {detail.lines.map((line) => (
                <form className="count-row" key={line.id} onSubmit={(event) => {
                  event.preventDefault();
                  const value = (counts[line.id] ?? line.counted_quantity ?? "").replace(",", ".");
                  void run(() => countInventoryLine(token, detail.session.id, line.id, value), "Количество записано.")
                    .then(() => openInventory(detail.session.id));
                }}>
                  <div><strong>{line.product}</strong><span className="subline">{line.location} · по системе: {line.system_quantity}</span></div>
                  <input aria-label={"Фактическое количество: " + line.product} inputMode="decimal"
                    value={counts[line.id] ?? line.counted_quantity ?? ""}
                    onChange={(event) => setCounts((current) => ({ ...current, [line.id]: event.target.value }))}
                    pattern="[0-9]+([.,][0-9]{1,6})?"
                    disabled={!canCount || detail.session.status !== "in_progress" || line.counted_quantity !== null} />
                  {canCount && detail.session.status === "in_progress" && line.counted_quantity === null &&
                    <button className="secondary-button" disabled={busy || !(counts[line.id] ?? "")}>Сохранить</button>}
                </form>
              ))}
              {canReview && detail.session.status === "counted" &&
                <button className="primary-button inventory-action" disabled={busy} onClick={() => void run(() => reviewInventory(token, detail.session.id), "Инвентаризация проверена.").then(() => openInventory(detail.session.id))}>Подтвердить проверку</button>}
              {canPost && detail.session.status === "reviewed" &&
                <button className="primary-button inventory-action" disabled={busy} onClick={() => {
                  if (window.confirm("Провести инвентаризацию и применить корректировки остатков?")) {
                    void run(() => postInventory(token, detail.session.id), "Инвентаризация проведена.").then(() => openInventory(detail.session.id));
                  }
                }}>Провести корректировки</button>}
              {detail.lines.some((line) => line.requires_independent_review || line.requires_evidence) &&
                <p className="footnote form-hint">Некоторые строки требуют независимой проверки или подтверждающих материалов. Проведение доступно только после серверной проверки всех условий.</p>}
            </section>
          )}
          {activeSession && <p className="footnote">Выбрана инвентаризация {activeSession.id.slice(0, 8)}.</p>}
        </div>
      )}
    </section>
  );
}
