import { FormEvent, useCallback, useState } from "react";
import QRScanner from "./QRScanner";
import Operations from "./Operations";
import ProjectsPanel from "./ProjectsPanel";
import { APP_VERSION } from "./version";
import {
  ApiError,
  AuthPrincipal,
  AuthSession,
  StockBalance,
  WarehouseUser,
  getCurrentUser,
  getStock,
  getUsers,
  login,
  logout
} from "./api";

type View = "stock" | "users" | "operations" | "projects";

const qualityLabels: Record<string, string> = {
  good: "Годный",
  inspection: "На проверке",
  quarantine: "Карантин",
  defective: "Брак",
  incomplete: "Некомплект"
};

function formatQuantity(value: string, precision: number): string {
  const [whole, fraction = ""] = value.split(".");
  const groupedWhole = whole.replace(/\B(?=(\d{3})+(?!\d))/g, "\u00a0");
  const visibleFraction = fraction.slice(0, precision).replace(/0+$/, "");
  return visibleFraction ? `${groupedWhole},${visibleFraction}` : groupedWhole;
}

export default function App() {
  const [session, setSession] = useState<AuthSession | null>(null);
  const [principal, setPrincipal] = useState<AuthPrincipal | null>(null);
  const [loginValue, setLoginValue] = useState("");
  const [password, setPassword] = useState("");
  const [stock, setStock] = useState<StockBalance[]>([]);
  const [stockCursor, setStockCursor] = useState<string | null>(null);
  const [users, setUsers] = useState<WarehouseUser[]>([]);
  const [usersCursor, setUsersCursor] = useState<string | null>(null);
  const [activeView, setActiveView] = useState<View>("stock");
  const [stockSearch, setStockSearch] = useState("");
  const [showQrScanner, setShowQrScanner] = useState(false);
  const [qualityFilter, setQualityFilter] = useState("all");
  const [usersSearch, setUsersSearch] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const loadInitialData = useCallback(async (token: string, permissions: string[]) => {
    const results = await Promise.allSettled([
      permissions.includes("stock.read") ? getStock(token) : Promise.resolve(null),
      permissions.includes("admin.users") ? getUsers(token) : Promise.resolve(null)
    ]);
    const stockResult = results[0];
    const usersResult = results[1];
    const unauthorized = results.find((result) =>
      result.status === "rejected" && result.reason instanceof ApiError && result.reason.status === 401
    );
    if (unauthorized && unauthorized.status === "rejected") throw unauthorized.reason;
    if (stockResult.status === "fulfilled") {
      setStock(stockResult.value?.items ?? []);
      setStockCursor(stockResult.value?.next_cursor ?? null);
    }
    if (usersResult.status === "fulfilled") {
      setUsers(usersResult.value?.items ?? []);
      setUsersCursor(usersResult.value?.next_cursor ?? null);
    }
    const failedSections = [
      stockResult.status === "rejected" ? "остатки" : "",
      usersResult.status === "rejected" ? "список сотрудников" : ""
    ].filter(Boolean);
    if (failedSections.length) {
      setError("Вход выполнен, но не удалось загрузить: " + failedSections.join(", ") + ". Можно повторить загрузку в соответствующем разделе.");
    }
  }, []);

  function clearLocalSession(message = "") {
    setSession(null);
    setPrincipal(null);
    setStock([]);
    setStockCursor(null);
    setUsers([]);
    setUsersCursor(null);
    setPassword("");
    setError(message);
  }

  function showRequestError(reason: unknown, fallback: string) {
    if (reason instanceof ApiError && reason.status === 401) {
      clearLocalSession("Сеанс завершён. Войдите в систему ещё раз.");
      return;
    }
    setError(reason instanceof Error ? reason.message : fallback);
  }

  async function handleLogin(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      const nextSession = await login(loginValue.trim(), password);
      const current = await getCurrentUser(nextSession.access_token);
      await loadInitialData(nextSession.access_token, current.permissions);
      setPrincipal(current);
      setSession(nextSession);
      setActiveView(current.permissions.includes("stock.read") ? "stock" : current.permissions.includes("admin.users") ? "users" : current.permissions.some((permission) => ["stock.receive", "stock.reserve", "inventory.count", "inventory.review", "inventory.post", "custody.manage", "transfer.manage", "procurement.request", "procurement.approve", "procurement.order", "procurement.receive", "procurement.claim", "supplier.manage"].includes(permission)) ? "operations" : current.permissions.some((permission) => ["project.read", "project.plan.prepare", "project.plan.review", "project.plan.approve", "project.bom.prepare", "project.bom.review", "project.bom.approve"].includes(permission)) ? "projects" : "stock");
      setPassword("");
    } catch (reason) {
      showRequestError(reason, "Не удалось войти в систему.");
    } finally {
      setBusy(false);
    }
  }

  async function handleRefresh() {
    if (!session || !principal) return;
    setBusy(true);
    setError("");
    try {
      if ((activeView === "stock" || activeView === "operations") && principal.permissions.includes("stock.read")) {
        const page = await getStock(session.access_token);
        setStock(page.items);
        setStockCursor(page.next_cursor);
      } else if (activeView === "users" && principal.permissions.includes("admin.users")) {
        const page = await getUsers(session.access_token);
        setUsers(page.items);
        setUsersCursor(page.next_cursor);
      }
    } catch (reason) {
      showRequestError(reason, "Не удалось обновить список.");
    } finally {
      setBusy(false);
    }
  }

  async function handleLoadMore() {
    if (!session || !principal) return;
    setBusy(true);
    setError("");
    try {
      if (activeView === "stock" && stockCursor) {
        const page = await getStock(session.access_token, 50, stockCursor);
        setStock((current) => [...current, ...page.items]);
        setStockCursor(page.next_cursor);
      } else if (activeView === "users" && usersCursor) {
        const page = await getUsers(session.access_token, 100, usersCursor);
        setUsers((current) => [...current, ...page.items]);
        setUsersCursor(page.next_cursor);
      }
    } catch (reason) {
      showRequestError(reason, "Не удалось загрузить следующую страницу.");
    } finally {
      setBusy(false);
    }
  }

  async function handleLogout() {
    if (session) {
      try {
        await logout(session.access_token);
      } catch {
        // Clear the local session even if the network is unavailable.
      }
    }
    clearLocalSession("");
  }

  if (!session || !principal) {
    return (
      <main className="page page-login">
        <section className="login-card">
          <div className="brand-mark" aria-hidden="true">QR</div>
          <p className="eyebrow">СИСТЕМА УЧЁТА</p>
          <h1>QR-Склад</h1>
          <p className="muted">Войдите под своей учётной записью.</p>
          <form onSubmit={handleLogin} className="login-form">
            <label>
              Логин
              <input
                autoComplete="username"
                value={loginValue}
                onChange={(event) => setLoginValue(event.target.value)}
                required
                maxLength={256}
                disabled={busy}
              />
            </label>
            <label>
              Пароль
              <input
                type="password"
                autoComplete="current-password"
                value={password}
                onChange={(event) => setPassword(event.target.value)}
                required
                maxLength={1024}
                disabled={busy}
              />
            </label>
            {error && <p className="error" role="alert">{error}</p>}
            <button className="primary-button" type="submit" disabled={busy}>
              {busy ? "Проверяем…" : "Войти"}
            </button>
          </form>
          <p className="footnote">Сеанс хранится только в памяти этой вкладки. После обновления страницы потребуется войти снова.</p>
          <p className="app-version">QR-Склад · v{APP_VERSION}</p>
        </section>
      </main>
    );
  }

  const canReadStock = principal.permissions.includes("stock.read");
  const canManageUsers = principal.permissions.includes("admin.users");
  const currentCursor = activeView === "stock" ? stockCursor : activeView === "users" ? usersCursor : null;
  const canOperate = principal.permissions.some((permission) => ["stock.receive", "stock.reserve", "inventory.count", "inventory.review", "inventory.post", "custody.manage", "transfer.manage", "procurement.request", "procurement.approve", "procurement.order", "procurement.receive", "procurement.claim", "supplier.manage"].includes(permission));
  const canProjects = principal.permissions.some((permission) => ["project.read", "project.plan.prepare", "project.plan.review", "project.plan.approve", "project.bom.prepare", "project.bom.review", "project.bom.approve"].includes(permission));
  const hasCurrentView = (activeView === "stock" && canReadStock) || (activeView === "users" && canManageUsers) || (activeView === "operations" && canOperate) || (activeView === "projects" && canProjects);
  const normalizedStockSearch = stockSearch.trim().toLocaleLowerCase("ru");
  const visibleStock = stock.filter((item) => {
    const values = [item.product, item.internal_code || "", item.location, item.section_code || ""];
    const matchesSearch = !normalizedStockSearch || values.some((value) => value.toLocaleLowerCase("ru").includes(normalizedStockSearch));
    return matchesSearch && (qualityFilter === "all" || item.quality_status === qualityFilter);
  });
  const normalizedUsersSearch = usersSearch.trim().toLocaleLowerCase("ru");
  const visibleUsers = users.filter((user) => {
    const values = [user.display_name, user.login, ...user.roles];
    return !normalizedUsersSearch || values.some((value) => value.toLocaleLowerCase("ru").includes(normalizedUsersSearch));
  });

  return (
    <main className="page">
      <header className="topbar">
        <div className="brand">
          <div className="brand-mark small" aria-hidden="true">QR</div>
          <div>
            <strong>QR-Склад</strong>
            <span>Управление складом</span>
          </div>
        </div>
        <div className="account">
          <div className="account-copy">
            <strong>{principal.display_name}</strong>
            <span>{principal.login}</span>
          </div>
          <button className="quiet-button" onClick={handleLogout}>Выйти</button>
        </div>
      </header>

      <section className="content">
        <div className="page-heading">
          <div>
            <p className="eyebrow">РАБОЧЕЕ МЕСТО</p>
            <h1>{activeView === "stock" ? "Остатки на складе" : activeView === "users" ? "Сотрудники" : activeView === "projects" ? "Проекты и спецификации" : "Складские операции"}</h1>
            <p className="muted">
              {activeView === "stock" ? "Текущие количества и резервы по местам хранения." : activeView === "users" ? "Учётные записи и назначенные роли." : activeView === "projects" ? "Проектные планы, версии и спецификации материалов." : "Приёмка, резервирование и инвентаризация."}
            </p>
          </div>
          {hasCurrentView && activeView !== "projects" && (
            <button className="secondary-button" onClick={handleRefresh} disabled={busy}>
              Обновить список
            </button>
          )}
        </div>

        {(canReadStock || canManageUsers || canProjects || canOperate) && (
          <nav className="view-tabs" aria-label="Разделы QR-Склада">
            {canReadStock && (
              <button className={activeView === "stock" ? "view-tab selected" : "view-tab"} onClick={() => { setActiveView("stock"); setError(""); }}>
                Остатки
              </button>
            )}
            {canManageUsers && (
              <button className={activeView === "users" ? "view-tab selected" : "view-tab"} onClick={() => { setActiveView("users"); setError(""); }}>
                Сотрудники
              </button>
            )}
            {canOperate && <button className={activeView === "operations" ? "view-tab selected" : "view-tab"} onClick={() => { setActiveView("operations"); setError(""); }}>Операции</button>}
            {canProjects && <button className={activeView === "projects" ? "view-tab selected" : "view-tab"} onClick={() => { setActiveView("projects"); setError(""); }}>Проекты</button>}
          </nav>
        )}

        {error && <p className="error banner" role="alert">{error}</p>}

        {!canReadStock && !canManageUsers && !canOperate && !canProjects ? (
          <section className="panel empty-state">
            Для этой учётной записи пока не назначен доступный раздел приложения. Обратитесь к администратору.
          </section>
        ) : activeView === "stock" && canReadStock ? (
          <section className="panel" aria-label="Остатки на складе">
            <div className="panel-heading">
              <strong>Складские остатки</strong>
              <span>{stock.length} позиций</span>
            </div>
            <div className="list-filters">
              <label className="search-field">
                <span>Поиск по загруженным материалам и местам</span>
                <input value={stockSearch} onChange={(event) => setStockSearch(event.target.value)} placeholder="Название, код, склад, секция" />
              </label>
              <button className="secondary-button qr-open-button" type="button" onClick={() => setShowQrScanner(true)}>Сканировать QR</button>
              <label className="filter-field">
                <span>Состояние</span>
                <select value={qualityFilter} onChange={(event) => setQualityFilter(event.target.value)}>
                  <option value="all">Все состояния</option>
                  <option value="good">Годный</option>
                  <option value="inspection">На проверке</option>
                  <option value="quarantine">Карантин</option>
                  <option value="defective">Брак</option>
                  <option value="incomplete">Некомплект</option>
                </select>
              </label>
              <span className="filter-count">Показано: {visibleStock.length} из {stock.length}</span>
            </div>
            {stock.length === 0 ? (
              <p className="empty-state">Остатков пока нет.</p>
            ) : visibleStock.length === 0 ? (
              <p className="empty-state">По заданным условиям ничего не найдено.</p>
            ) : (
              <div className="table-scroll">
                <table>
                  <thead>
                    <tr>
                      <th>Материал</th>
                      <th>Место хранения</th>
                      <th>Состояние</th>
                      <th>Количество</th>
                      <th>В резерве</th>
                    </tr>
                  </thead>
                  <tbody>
                    {visibleStock.map((item) => (
                      <tr key={item.id}>
                        <td data-label="Материал">
                          <strong className="product-name">{item.product}</strong>
                          {item.internal_code && <span className="subline">{item.internal_code}</span>}
                        </td>
                        <td data-label="Место хранения">
                          {item.location}
                          {item.section_code && <span className="subline">{item.section_code}</span>}
                        </td>
                        <td data-label="Состояние">{qualityLabels[item.quality_status] ?? item.quality_status}</td>
                        <td data-label="Количество" className="number-cell">{formatQuantity(item.quantity, item.quantity_precision)} {item.unit}</td>
                        <td data-label="В резерве" className="number-cell">{formatQuantity(item.reserved_quantity, item.quantity_precision)} {item.unit}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>
        ) : activeView === "operations" && canOperate ? (
          <Operations token={session.access_token} permissions={principal.permissions} stock={stock} onRefreshStock={handleRefresh} />
        ) : activeView === "projects" && canProjects ? (
          <ProjectsPanel token={session.access_token} permissions={principal.permissions} />
        ) : activeView === "users" && canManageUsers ? (
          <section className="panel" aria-label="Список сотрудников">
            <div className="panel-heading">
              <strong>Учётные записи</strong>
              <span>{users.length} в списке</span>
            </div>
            <div className="list-filters">
              <label className="search-field">
                <span>Поиск по загруженным сотрудникам, логинам и ролям</span>
                <input value={usersSearch} onChange={(event) => setUsersSearch(event.target.value)} placeholder="Имя, логин или роль" />
              </label>
              <span className="filter-count">Показано: {visibleUsers.length} из {users.length}</span>
            </div>
            {users.length === 0 ? (
              <p className="empty-state">Сотрудники не найдены.</p>
            ) : visibleUsers.length === 0 ? (
              <p className="empty-state">По заданным условиям ничего не найдено.</p>
            ) : (
              <div className="table-scroll">
                <table>
                  <thead>
                    <tr>
                      <th>Сотрудник</th>
                      <th>Логин</th>
                      <th>Роли</th>
                      <th>Статус</th>
                      <th>Создан</th>
                    </tr>
                  </thead>
                  <tbody>
                    {visibleUsers.map((user) => (
                      <tr key={user.user_id}>
                        <td data-label="Сотрудник">{user.display_name}</td>
                        <td data-label="Логин" className="login-cell">{user.login}</td>
                        <td data-label="Роли">
                          <div className="role-list">
                            {user.roles.length
                              ? user.roles.map((role) => <span className="role-chip" key={role}>{role}</span>)
                              : <span className="muted">Нет ролей</span>}
                          </div>
                        </td>
                        <td data-label="Статус">
                          <span className={user.is_active ? "status active" : "status inactive"}>
                            {user.is_active ? "Активен" : "Отключён"}
                          </span>
                        </td>
                        <td data-label="Создан">{new Date(user.created_at).toLocaleDateString("ru-RU")}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
            <p className="footnote panel-note">Здесь показаны назначенные роли. Должности, функциональные группы и индивидуальные исключения доступа пока не отображаются.</p>
          </section>
        ) : null}

        {hasCurrentView && currentCursor && (
          <div className="panel-footer">
            <button className="secondary-button" onClick={handleLoadMore} disabled={busy}>
              {busy ? "Загрузка…" : "Показать ещё"}
            </button>
          </div>
        )}
        <p className="footnote page-footnote">Доступные разделы и действия определяются правами учётной записи. Операции выполняются через API с ключами идемпотентности.</p>
        <p className="app-version page-version">QR-Склад · v{APP_VERSION}</p>
      </section>
      {showQrScanner && (
        <QRScanner
          onDetected={(value) => { setStockSearch(value); setShowQrScanner(false); }}
          onClose={() => setShowQrScanner(false)}
        />
      )}
    </main>
  );
}
