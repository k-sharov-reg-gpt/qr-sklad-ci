export interface AuthSession {
  access_token: string;
  token_type: "Bearer";
  expires_in: number;
  user_id: string;
}

export interface AuthPrincipal {
  user_id: string;
  login: string;
  display_name: string;
  roles: string[];
  permissions: string[];
}

export interface WarehouseUser {
  user_id: string;
  login: string;
  display_name: string;
  is_active: boolean;
  created_at: string;
  roles: string[];
}

export interface UserPage {
  items: WarehouseUser[];
  next_cursor: string | null;
}

export interface StockBalance {
  id: string;
  product_id: string;
  internal_code: string | null;
  product: string;
  location_id: string;
  location: string;
  lot_id: string | null;
  quality_status: string;
  section_code: string | null;
  quantity: string;
  reserved_quantity: string;
  unit: string;
  quantity_precision: number;
}

export interface StockPage {
  items: StockBalance[];
  next_cursor: string | null;
}

export class ApiError extends Error {
  constructor(message: string, public readonly status: number) {
    super(message);
    this.name = "ApiError";
  }
}

interface ApiErrorBody {
  error?: string;
  message?: string;
}

async function request<T>(path: string, token?: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  headers.set("Accept", "application/json");
  if (init.body) headers.set("Content-Type", "application/json");
  if (token) headers.set("Authorization", `Bearer ${token}`);

  const response = await fetch(path, {
    ...init,
    headers,
    credentials: "same-origin",
    cache: "no-store"
  });
  const body = await response.json().catch(() => null) as T | ApiErrorBody | null;

  if (!response.ok) {
    const detail = body && typeof body === "object" && "message" in body
      ? (body as ApiErrorBody).message
      : undefined;
    throw new ApiError(detail || `Ошибка запроса: HTTP ${response.status}`, response.status);
  }
  return body as T;
}

export function login(loginValue: string, password: string): Promise<AuthSession> {
  return request<AuthSession>("/v1/auth/login", undefined, {
    method: "POST",
    body: JSON.stringify({ login: loginValue, password })
  });
}

export function getCurrentUser(token: string): Promise<AuthPrincipal> {
  return request<AuthPrincipal>("/v1/auth/me", token);
}

export function getStock(token: string, limit = 50, after?: string): Promise<StockPage> {
  const query = new URLSearchParams({ limit: String(limit) });
  if (after) query.set("after", after);
  return request<StockPage>(`/v1/stock?${query.toString()}`, token);
}

export function getUsers(token: string, limit = 100, after?: string): Promise<UserPage> {
  const query = new URLSearchParams({ limit: String(limit) });
  if (after) query.set("after", after);
  return request<UserPage>(`/v1/admin/users?${query.toString()}`, token);
}

export function logout(token: string): Promise<{ logged_out: boolean }> {
  return request<{ logged_out: boolean }>("/v1/auth/logout", token, { method: "POST" });
}

export interface InventorySession {
  id: string; status: string; started_at: string; notes: string;
  line_count: number; uncounted_line_count: number; discrepancy_line_count: number;
}
export interface InventoryLine {
  id: string; line_no: number; product: string; internal_code: string | null;
  location: string; system_quantity: string; counted_quantity: string | null;
  discrepancy: string; count_revision: number; requires_independent_review: boolean;
  requires_evidence: boolean;
}
export interface InventoryDetail {
  session: { id: string; status: string; notes: string };
  lines: InventoryLine[]; next_after_line_no: number | null;
}
export interface CommandResult { result: Record<string, unknown>; event_id: string | null; replayed: boolean; }
async function command<T>(path: string, token: string, body: unknown): Promise<T> {
  return request<T>(path, token, {
    method: "POST",
    headers: { "Idempotency-Key": crypto.randomUUID() },
    body: JSON.stringify(body)
  });
}
export function createStockReceipt(token: string, body: {
  product_id: string; location_id: string; quantity: string; lot_id?: string | null;
  quality_status: string; section_code: string;
}): Promise<CommandResult> {
  return command("/v1/stock/receipts", token, body);
}
export function createReservation(token: string, body: {
  stock_balance_id: string; quantity: string; purpose_type: string; purpose_ref?: string | null;
}): Promise<CommandResult> {
  return command("/v1/reservations", token, body);
}
export function getInventory(token: string): Promise<{ items: InventorySession[] }> {
  return request("/v1/inventory?limit=100", token);
}
export function getInventoryDetail(token: string, id: string): Promise<InventoryDetail> {
  return request("/v1/inventory/" + encodeURIComponent(id) + "?limit=200", token);
}
export function startInventory(token: string, location_id: string, notes: string): Promise<CommandResult> {
  return command("/v1/inventory", token, { location_id, notes });
}
export function countInventoryLine(token: string, sessionId: string, lineId: string, counted_quantity: string): Promise<CommandResult> {
  return command("/v1/inventory/" + encodeURIComponent(sessionId) + "/lines/" + encodeURIComponent(lineId) + "/count", token, { counted_quantity });
}
export function reviewInventory(token: string, sessionId: string): Promise<CommandResult> {
  return command("/v1/inventory/" + encodeURIComponent(sessionId) + "/review", token, {});
}
export function postInventory(token: string, sessionId: string): Promise<CommandResult> {
  return command("/v1/inventory/" + encodeURIComponent(sessionId) + "/post", token, {});
}

export interface ReservationSummary {
  id: string; status: string; purpose_type: string; purpose_ref: string | null;
  created_at: string; quantity: string; remaining_quantity: string; line_count: number;
}
export interface ReservationDetail {
  reservation: { id: string; status: string; purpose_type: string; purpose_ref: string | null };
  lines: Array<{ id: string; line_no: number; product: string; quantity: string; remaining_quantity: string; quality_status: string; location: string }>;
}
export interface CustodySummary {
  id: string; status: string; recipient_type: string; recipient_ref: string;
  purpose_type: string; purpose_ref: string | null; handed_over_at: string;
  expected_return_at: string | null; line_count: number; outstanding_quantity: string;
}
export interface CustodyDetail {
  custody: { id: string; status: string; recipient_type: string; recipient_ref: string; expected_return_at: string | null };
  lines: Array<{ id: string; line_no: number; product: string; source_location: string; quantity_handed_over: string; quantity_returned: string; quantity_damaged: string; quantity_lost: string }>;
}
export function getReservations(token: string): Promise<{ items: ReservationSummary[] }> {
  return request("/v1/reservations?limit=100", token);
}
export function getReservationDetail(token: string, id: string): Promise<ReservationDetail> {
  return request("/v1/reservations/" + encodeURIComponent(id) + "?limit=200", token);
}
export function applyReservationAction(token: string, id: string, lineId: string, quantity: string, action: "release" | "fulfil"): Promise<CommandResult> {
  return command("/v1/reservations/" + encodeURIComponent(id) + "/" + action, token, { line_id: lineId, quantity });
}
export function getCustody(token: string): Promise<{ items: CustodySummary[] }> {
  return request("/v1/custody?limit=100", token);
}
export function getCustodyDetail(token: string, id: string): Promise<CustodyDetail> {
  return request("/v1/custody/" + encodeURIComponent(id) + "?limit=200", token);
}
export function createCustody(token: string, body: {
  recipient_type: string; recipient_ref: string; purpose_type: string; purpose_ref: string | null;
  expected_return_at: string | null;
  lines: Array<{ product_id: string; source_balance_id: string; quantity: string }>;
}): Promise<CommandResult> {
  return command("/v1/custody", token, body);
}
export function returnCustodyLine(token: string, custodyId: string, lineId: string, quantity: string, condition: "good" | "damaged" | "lost"): Promise<CommandResult> {
  return command("/v1/custody/" + encodeURIComponent(custodyId) + "/returns", token, { line_id: lineId, quantity, condition });
}

export function subtractDecimalStrings(value: string, ...deductions: string[]): string {
  const toUnits = (input: string): bigint => {
    const [whole, fraction = ""] = input.split(".");
    return BigInt(whole || "0") * 1000000n + BigInt((fraction + "000000").slice(0, 6));
  };
  let result = toUnits(value);
  for (const deduction of deductions) result -= toUnits(deduction);
  if (result < 0n) result = 0n;
  const whole = (result / 1000000n).toString();
  const fraction = (result % 1000000n).toString().padStart(6, "0").replace(/0+$/, "");
  return fraction ? whole + "." + fraction : whole;
}


export interface TransferSummary {
  id: string; status: string; source_location_id: string; destination_location_id: string;
  line_count: number; planned_quantity: string; dispatched_quantity: string;
  received_quantity: string; remaining_in_transit: string; quantity_reversed: string;
  available_to_reverse: string;
}
export interface TransferLine {
  id: string; line_no: number; product_id: string; planned_quantity: string;
  dispatched_quantity: string; received_quantity: string; remaining_in_transit: string;
  quantity_reversed: string; available_to_reverse: string; product?: string;
}
export interface TransferDetail {
  transfer: { id: string; status: string; source_location_id: string; destination_location_id: string; [key: string]: unknown };
  lines: TransferLine[];
  next_after_line_no: number | null;
}
export function getTransfers(token: string): Promise<{ items: TransferSummary[]; next_cursor: string | null }> {
  return request("/v1/transfers?limit=100", token);
}
export function getTransferDetail(token: string, id: string): Promise<TransferDetail> {
  return request("/v1/transfers/" + encodeURIComponent(id) + "?limit=200", token);
}
export function dispatchTransfer(token: string, id: string): Promise<CommandResult> {
  return command("/v1/transfers/" + encodeURIComponent(id) + "/dispatch", token, {});
}
export function receiveTransfer(token: string, id: string, receipts: Array<{ line_id: string; quantity: string }>): Promise<CommandResult> {
  return command("/v1/transfers/" + encodeURIComponent(id) + "/receive", token, { receipts });
}
export function cancelTransfer(token: string, id: string, reason: string): Promise<CommandResult> {
  return command("/v1/transfers/" + encodeURIComponent(id) + "/cancel", token, { reason });
}

export function reverseTransferLine(token: string, transferId: string, lineId: string, quantity: string, reason: string): Promise<CommandResult> {
  return command("/v1/transfers/" + encodeURIComponent(transferId) + "/lines/" + encodeURIComponent(lineId) + "/reverse", token, { quantity, reason });
}


export interface PurchaseRequestSummary {
  id: string; request_code: string; title: string; project_id: string | null;
  status: string; notes: string; created_at: string; line_count: number;
}
export interface PurchaseRequestDetail {
  purchase_request: PurchaseRequestSummary & { submitted_at: string | null; review_notes: string | null };
  lines: Array<{ id: string; line_no: number; product_id: string; product: string; internal_code: string | null; requested_quantity: string; notes: string }>;
}
export interface SupplierSummary { id: string; supplier_code: string; name: string; notes: string; is_active: boolean; }
export interface PurchaseOrderSummary {
  id: string; order_code: string; status: string; request_id: string; request_code: string;
  supplier_id: string; supplier: string; line_count: number; ordered_quantity: string; received_quantity: string;
}
export function getPurchaseRequests(token: string): Promise<{ items: PurchaseRequestSummary[] }> {
  return request("/v1/purchase-requests?limit=100", token);
}
export function getPurchaseRequestDetail(token: string, id: string): Promise<PurchaseRequestDetail> {
  return request("/v1/purchase-requests/" + encodeURIComponent(id), token);
}
export function getSuppliers(token: string): Promise<{ items: SupplierSummary[] }> {
  return request("/v1/suppliers?limit=200", token);
}
export function getPurchaseOrders(token: string): Promise<{ items: PurchaseOrderSummary[] }> {
  return request("/v1/purchase-orders?limit=100", token);
}
export function createSupplier(token: string, supplier_code: string, name: string, notes: string): Promise<CommandResult> {
  return command("/v1/suppliers", token, { supplier_code, name, notes });
}
export function createPurchaseRequest(token: string, request_code: string, title: string, notes: string): Promise<CommandResult> {
  return command("/v1/purchase-requests", token, { request_code, title, notes });
}
export function addPurchaseRequestLine(token: string, requestId: string, line_no: number, product_id: string, requested_quantity: string, notes: string): Promise<CommandResult> {
  return command("/v1/purchase-requests/" + encodeURIComponent(requestId) + "/lines", token, { line_no, product_id, requested_quantity, notes });
}
export function submitPurchaseRequest(token: string, requestId: string): Promise<CommandResult> {
  return command("/v1/purchase-requests/" + encodeURIComponent(requestId) + "/submit", token, {});
}
export function reviewPurchaseRequest(token: string, requestId: string, approved: boolean, notes: string): Promise<CommandResult> {
  return command("/v1/purchase-requests/" + encodeURIComponent(requestId) + "/review", token, { approved, notes });
}
export function createPurchaseOrder(token: string, order_code: string, request_id: string, supplier_id: string): Promise<CommandResult> {
  return command("/v1/purchase-orders", token, { order_code, request_id, supplier_id });
}
export function approvePurchaseOrder(token: string, orderId: string): Promise<CommandResult> {
  return command("/v1/purchase-orders/" + encodeURIComponent(orderId) + "/approve", token, {});
}


export interface PurchaseOrderDetail {
  purchase_order: { id: string; order_code: string; status: string; request_id: string; request_code: string; supplier_id: string; supplier_code: string; supplier: string; created_by: string; created_at: string; approved_by: string | null; approved_at: string | null };
  lines: Array<{ id: string; line_no: number; request_line_id: string; product_id: string; internal_code: string | null; product: string; ordered_quantity: string; received_quantity: string; outstanding_quantity: string; notes: string }>;
  receipts: Array<{ id: string; receipt_code: string; source_reference: string; received_at: string; lines: Array<{ id: string; order_line_id: string; quantity_received: string; quantity_accepted: string; stock_event_id: string | null; discrepancy_reason: string | null }> }>;
}
export interface PurchaseClaimSummary {
  id: string; status: string; reason: string; resolution_notes: string | null; created_at: string;
  resolved_at: string | null; receipt_id: string; order_line_id: string; quantity_received: string;
  quantity_accepted: string; order_code: string; supplier: string;
}
export function getPurchaseOrderDetail(token: string, id: string): Promise<PurchaseOrderDetail> {
  return request("/v1/purchase-orders/" + encodeURIComponent(id), token);
}
export function getPurchaseClaims(token: string): Promise<{ items: PurchaseClaimSummary[] }> {
  return request("/v1/purchase-claims", token);
}
export function recordPurchaseReceipt(token: string, orderId: string, receipt_code: string, source_reference: string,
  lines: Array<{ order_line_id: string; quantity_received: string; quantity_accepted: string; location_id?: string; lot_id?: string; discrepancy_reason?: string; section_code?: string }>): Promise<CommandResult> {
  return command("/v1/purchase-orders/" + encodeURIComponent(orderId) + "/receipts", token, { receipt_code, source_reference, lines });
}
export function resolvePurchaseClaim(token: string, claimId: string, status: "investigating" | "resolved" | "closed", notes: string): Promise<CommandResult> {
  return command("/v1/purchase-claims/" + encodeURIComponent(claimId) + "/resolve", token, { status, notes });
}


export interface ProjectSummary {
  id: string; project_code: string; name: string; description: string; status: string;
  created_at: string; updated_at: string; plan_version_count: number; bom_version_count: number;
}
export interface ProjectVersion {
  id: string; version_no: number; status: string; title: string; summary?: string;
  plan_version_id?: string | null; source_version_id?: string | null;
  technical_review_notes?: string | null; submitted_at?: string | null;
}
export interface ProjectDetail {
  project: { id: string; project_code: string; name: string; description: string; status: string };
  plan_versions: ProjectVersion[];
  bom_versions: ProjectVersion[];
}
export interface PlanDetail {
  plan_version: ProjectVersion & { project_id: string; project_code: string; summary: string };
  items: Array<{ id: string; line_no: number; stage_key: string; title: string; description: string; sequence_no: number; planned_start: string | null; planned_finish: string | null }>;
}
export interface BomDetail {
  bom_version: ProjectVersion & { project_id: string; project_code: string; plan_version_id: string };
  lines: Array<{ id: string; line_no: number; product_id: string; internal_code: string | null; product: string; base_unit: string; stage_key: string | null; required_quantity: string; notes: string }>;
}
export function getProjects(token: string): Promise<{ items: ProjectSummary[]; next_cursor: string | null }> {
  return request("/v1/projects?limit=100", token);
}
export function getProjectDetail(token: string, id: string): Promise<ProjectDetail> {
  return request("/v1/projects/" + encodeURIComponent(id), token);
}
export function createProject(token: string, project_code: string, name: string, description: string): Promise<CommandResult> {
  return command("/v1/projects", token, { project_code, name, description });
}
export function createProjectPlan(token: string, projectId: string, title: string, summary: string): Promise<CommandResult> {
  return command("/v1/projects/" + encodeURIComponent(projectId) + "/plan-versions", token, { title, summary });
}
export function getProjectPlan(token: string, id: string): Promise<PlanDetail> {
  return request("/v1/project-plan-versions/" + encodeURIComponent(id), token);
}
export function addProjectPlanItem(token: string, id: string, body: {
  line_no: number; stage_key: string; title: string; description: string;
  sequence_no: number; planned_start: string | null; planned_finish: string | null;
}): Promise<CommandResult> {
  return command("/v1/project-plan-versions/" + encodeURIComponent(id) + "/items", token, body);
}
export function submitProjectPlan(token: string, id: string): Promise<CommandResult> {
  return command("/v1/project-plan-versions/" + encodeURIComponent(id) + "/submit", token, {});
}
export function reviewProjectPlan(token: string, id: string, approved: boolean, notes: string): Promise<CommandResult> {
  return command("/v1/project-plan-versions/" + encodeURIComponent(id) + "/technical-review", token, { approved, notes });
}
export function approveProjectPlan(token: string, id: string): Promise<CommandResult> {
  return command("/v1/project-plan-versions/" + encodeURIComponent(id) + "/approve", token, {});
}
export function createBomVersion(token: string, projectId: string, plan_version_id: string, title: string): Promise<CommandResult> {
  return command("/v1/projects/" + encodeURIComponent(projectId) + "/bom-versions", token, { plan_version_id, title });
}
export function getBomVersion(token: string, id: string): Promise<BomDetail> {
  return request("/v1/bom-versions/" + encodeURIComponent(id), token);
}
export function addBomLine(token: string, id: string, body: {
  line_no: number; product_id: string; stage_key: string | null; required_quantity: string; notes: string;
}): Promise<CommandResult> {
  return command("/v1/bom-versions/" + encodeURIComponent(id) + "/lines", token, body);
}
export function submitBomVersion(token: string, id: string): Promise<CommandResult> {
  return command("/v1/bom-versions/" + encodeURIComponent(id) + "/submit", token, {});
}
export function reviewBomVersion(token: string, id: string, approved: boolean, notes: string): Promise<CommandResult> {
  return command("/v1/bom-versions/" + encodeURIComponent(id) + "/technical-review", token, { approved, notes });
}
export function approveBomVersion(token: string, id: string): Promise<CommandResult> {
  return command("/v1/bom-versions/" + encodeURIComponent(id) + "/approve", token, {});
}
