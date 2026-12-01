import { useEffect, useRef, useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import api, { companyFoundationApi } from '@/lib/api';
import { useAuthStore } from '@/stores/auth.store';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import CreateInvoiceDialog from '@/pages/payable/CreateInvoiceDialog';
import { Link } from 'react-router-dom';

const base = '/company/intake';
const labels: Record<string, string> = {
  draft: 'ร่างส่วนตัว', admin_pending: 'รอแอดมินตรวจ', submitter_action: 'ต้องเพิ่มข้อมูล', accounting_pending: 'รอบัญชีตรวจ',
  accounting_confirmed: 'บัญชียืนยันแล้ว', rejected: 'ปฏิเสธ', cancelled: 'ยกเลิก',
};
type Classification = {
  category: string; description: string; occurred_on: string; supplier_name: string; document_number: string;
  subtotal: string; vat_amount: string; total_amount: string; payment_status: string;
  account_code: string; accounting_date: string | null; vat_treatment: string; wht_treatment: string;
};
type Submission = { id: string; company_id: string; branch_id: string | null; brand_id: string | null;
  submitted_by: string; original_text: string; classification: Classification; version: number; status: string };
type PostingAccount = { id: string; code: string; name: string; is_header: boolean; is_active: boolean };
type PostingLine = { account_id: string; debit_amount: string; credit_amount: string };
const blankLines = (): PostingLine[] => [
  { account_id: '', debit_amount: '', credit_amount: '' },
  { account_id: '', debit_amount: '', credit_amount: '' },
];
type Detail = { payable: { id: string; number: string; status: string; total_amount: string; allocated_amount: string; wht_amount: string; net_paid: string; remaining_amount: string } | null; submission: Submission; possible_duplicates: Submission[];
  accounting_entry: { id: string; number: string; mode: string; is_posted: boolean; is_reversed: boolean } | null;
  events: { action: string; version: number; actor_id: string; reason: string; created_at: string; snapshot: { evidence_manifest?: { id: string; sha256: string }[] } }[] };
const today = () => new Intl.DateTimeFormat('sv-SE', { timeZone: 'Asia/Bangkok' }).format(new Date());
const blank = (): Classification => ({ category: 'expense', description: '', occurred_on: today(),
  supplier_name: '', document_number: '', subtotal: '', vat_amount: '0', total_amount: '', payment_status: 'unpaid',
  account_code: '', accounting_date: null, vat_treatment: 'pending', wht_treatment: 'pending' });
const message = (error: unknown) => {
  const item = error as { response?: { status?: number; data?: { detail?: unknown } } };
  if (item.response?.status === 404) return 'ส่วนรับข้อมูลยังไม่เปิดใช้ หรือไม่พบรายการในขอบเขตสิทธิ์';
  const rawDetail = item.response?.data?.detail;
  if (Array.isArray(rawDetail)) return 'กรุณาตรวจข้อมูล: ' + rawDetail.map((entry: { loc?: string[]; msg?: string }) => `${entry.loc?.slice(1).join('.') ?? ''} ${entry.msg ?? ''}`).join(' / ');
  const detail = rawDetail as { code?: string } | undefined;
  const codes: Record<string, string> = {
    evidence_or_reason_required: 'กรุณาแนบหลักฐาน หรือระบุเหตุผลที่ไม่มีหลักฐานอย่างน้อย 5 ตัวอักษร',
    evidence_already_attached: 'รูปนี้แนบในรายการแล้ว ไม่ต้องส่งซ้ำ',
    evidence_locked: 'ส่งตรวจแล้ว ต้องให้แอดมินส่งกลับก่อนเพิ่มหลักฐาน',
    evidence_size_limit: 'รูปต้องมีขนาดไม่เกิน 5 MB',
    stale_version: 'ข้อมูลเปลี่ยนแล้ว กรุณาเปิดรายการล่าสุดก่อนตรวจใหม่',
    maker_checker_conflict: 'ผู้ส่งไม่สามารถยืนยันรายการของตนเองได้',
    duplicate_resolution_required: 'มีรายการที่อาจซ้ำ กรุณาระบุเหตุผลที่ยืนยันว่าเป็นคนละรายการ',
    accounting_fields_required: 'กรุณาระบุรหัสบัญชี วันที่บัญชี และผลตรวจภาษีให้ครบ',
    amount_mismatch: 'ยอดก่อนภาษีบวก VAT ต้องเท่ากับยอดรวม',
    business_changes_require_admin_review: 'ข้อมูลธุรกิจเปลี่ยน ต้องส่งกลับแอดมินตรวจใหม่',
    idempotency_conflict: 'คำขอเดิมมีข้อมูลต่างกัน กรุณาตรวจรายการที่รับไว้ก่อนส่งใหม่',
    accounting_permission_required: 'ต้องมีสิทธิ์ตรวจ Intake ดูบัญชี และสร้างรายการบัญชีเดิม จึงจะลงบัญชีได้',
    posting_decision_required: 'กรุณาเลือกคู่บัญชี หรือระบุเลขสมุดรายวันเดิม',
    journal_total_mismatch: 'ยอดเดบิตและเครดิตต้องเท่ากับยอดรวมของรายการที่อนุมัติ',
    classification_account_mismatch: 'บัญชีหลักต้องเป็นบัญชีฝั่งเดบิตของรายการนี้',
    journal_account_unavailable: 'บัญชีที่เลือกถูกปิดใช้ กรุณาเลือกจากผังบัญชีปัจจุบัน',
    journal_not_available_in_submission_scope: 'ไม่พบสมุดรายวันที่ลงบัญชีแล้วและยังไม่กลับรายการ ในบริษัทและสาขาของเอกสารนี้',
    supporting_document_requires_existing_journal: 'เอกสารประกอบต้องอ้างอิงสมุดรายวันเดิม ไม่สร้างยอดบัญชีใหม่',
    source_journal_exists_without_confirmation: 'พบสมุดรายวันของรายการนี้แล้ว แต่หลักฐานยืนยันไม่ครบ ต้องตรวจรายการเดิมก่อน ไม่ลงซ้ำ',
  };
  return detail?.code ? codes[detail.code] ?? `ดำเนินการไม่ได้ (${detail.code})` : 'ดำเนินการไม่สำเร็จ กรุณาตรวจข้อมูลและลองใหม่';
};

function ClassificationFields({ value, set, accounting = false, businessLocked = false, hideAccountCode = false }: {
  value: Classification; set: (next: Classification) => void; accounting?: boolean; businessLocked?: boolean; hideAccountCode?: boolean;
}) {
  const field = (key: keyof Classification, label: string, type = 'text') => <label className="grid gap-1 text-sm" key={key}>
    {label}<Input disabled={businessLocked && !['account_code', 'accounting_date'].includes(key)} type={type}
      value={value[key] ?? ''} onChange={e => set({ ...value, [key]: e.target.value || (key === 'accounting_date' ? null : '') })} />
  </label>;
  const choice = (key: keyof Classification, label: string, options: [string, string][], locked = false) =>
    <label className="grid gap-1 text-sm" key={key}>{label}<select disabled={locked} className="h-10 rounded-md border bg-background px-3"
      value={value[key] ?? ''} onChange={e => set({ ...value, [key]: e.target.value })}>
      {options.map(([id, name]) => <option value={id} key={id}>{name}</option>)}
    </select></label>;
  return <div className="grid gap-3 sm:grid-cols-2">
    {choice('category', 'ประเภท', [['expense', 'รายจ่าย'], ['material_purchase', 'ซื้อวัตถุดิบ/สินค้า'],
      ['equipment_purchase', 'ซื้ออุปกรณ์'], ['supporting_document', 'เอกสารประกอบ']], businessLocked)}
    {field('description', 'รายละเอียด')}{field('occurred_on', 'วันที่เกิดรายการ', 'date')}
    {field('supplier_name', 'คู่ค้า')}{field('document_number', 'เลขเอกสาร')}
    {field('subtotal', 'ยอดก่อน VAT', 'number')}{field('vat_amount', 'VAT ตามเอกสาร', 'number')}
    {field('total_amount', 'ยอดรวม', 'number')}
    {choice('payment_status', 'สถานะที่ผู้ส่งระบุ (ไม่ใช่หลักฐานจ่ายเงิน)', [['unpaid', 'ยังไม่จ่าย'], ['partial', 'จ่ายบางส่วน'], ['paid', 'จ่ายครบ']], businessLocked)}
    {accounting && <>{!hideAccountCode && field('account_code', 'รหัสบัญชี')}{field('accounting_date', 'วันที่ลงบัญชี', 'date')}
      {choice('vat_treatment', 'ผลตรวจ VAT', [['pending', 'รอตรวจ'], ['not_registered', 'ไม่ได้จด VAT'], ['claimable', 'ใช้สิทธิได้'], ['nonclaimable', 'ใช้สิทธิไม่ได้'], ['not_applicable', 'ไม่เกี่ยวข้อง']])}
      {choice('wht_treatment', 'ผลตรวจหัก ณ ที่จ่าย', [['pending', 'รอตรวจ'], ['reviewed_applicable', 'ตรวจแล้ว มีประเด็นหัก ณ ที่จ่าย'], ['not_applicable', 'ไม่เกี่ยวข้อง']])}</>}
  </div>;
}

export default function CompanyIntakePage() {
  const auth = useAuthStore();
  return <IntakeWorkspace key={`${auth.companyId}:${auth.brandId}:${auth.branchId}:${auth.user?.id}`} />;
}

function IntakeWorkspace() {
  const auth = useAuthStore();
  const has = (code: string) => auth.permissions.includes('*') || auth.permissions.includes(code);
  const cache = useQueryClient();
  const controller = useRef(new AbortController());
  useEffect(() => { controller.current = new AbortController(); return () => controller.current.abort(); }, []);
  const config = () => ({ signal: controller.current.signal });
  const [state, setState] = useState('');
  const [page, setPage] = useState(0);
  const [checked, setChecked] = useState<Record<string, number>>({});
  const [uploads, setUploads] = useState<{ file: File; id: string; submissionId: string }[]>([]);
  const [selected, setSelected] = useState<string | null>(null);
  const [classification, setClassification] = useState(blank);
  const [reason, setReason] = useState('');
  const [duplicateResolution, setDuplicateResolution] = useState('');
  const [text, setText] = useState('');
  const [busy, setBusy] = useState(false);
  const [linkOpen, setLinkOpen] = useState(false);
  const [error, setError] = useState('');
  const [postingMode, setPostingMode] = useState<'new' | 'existing'>('new');
  const [postingLines, setPostingLines] = useState<PostingLine[]>(blankLines);
  const [entryNumber, setEntryNumber] = useState('');
  const requestId = useRef(crypto.randomUUID());
  const exportRequest = useRef<{ signature: string; id: string } | null>(null);
  const scope = [auth.companyId, auth.brandId, auth.branchId, auth.user?.id];
  const authorized = ['intake.submit', 'intake.admin.review', 'intake.accounting.review'].some(has);
  const canPost = has('intake.accounting.review') && has('accounting.invoice.create') && has('accounting.report.view');
  const context = useQuery({ queryKey: ['intake-context', ...scope], queryFn: async ({ signal }) => (await companyFoundationApi.context(signal)).data.data, enabled: authorized });
  const list = useQuery({ queryKey: ['intake-list', ...scope, state, page], queryFn: async ({ signal }) =>
    (await api.get<{ data: Submission[] }>(base, { signal, params: { state: state || undefined, offset: page * 50 } })).data.data, enabled: authorized, retry: false });
  const history = useQuery({ queryKey: ['intake-export-history', ...scope], queryFn: async ({ signal }) =>
    (await api.get<{ data: { id: string; created_at: string; item_count: number }[] }>(`${base}/exports/history`, { signal })).data.data,
    enabled: authorized && has('intake.accounting.review'), retry: false });
  const detail = useQuery({ queryKey: ['intake-detail', ...scope, selected], queryFn: async ({ signal }) =>
    (await api.get<{ data: Detail }>(`${base}/${selected}`, { signal })).data.data, enabled: !!selected && authorized, retry: false });
  const evidence = useQuery({ queryKey: ['intake-evidence', ...scope, selected], queryFn: async ({ signal }) =>
    (await api.get<{ data: { id: string; media_type: string }[] }>(`${base}/${selected}/evidence`, { signal })).data.data, enabled: !!selected && authorized, retry: false });
  const accounts = useQuery({ queryKey: ['intake-posting-accounts', ...scope], queryFn: async ({ signal }) =>
    (await api.get<{ data: PostingAccount[] }>('/accounting/accounts', { signal, params: { tree: false } })).data.data,
    enabled: canPost && detail.data?.submission.status === 'accounting_pending', retry: false });
  useEffect(() => {
    if (detail.data) {
      setClassification(detail.data.submission.classification); setText(detail.data.submission.original_text); setReason(''); setDuplicateResolution('');
      setPostingMode(detail.data.submission.classification.category === 'supporting_document' ? 'existing' : 'new');
      setPostingLines(blankLines()); setEntryNumber('');
    }
  }, [detail.data]);
  const refresh = async () => {
    await cache.invalidateQueries({ queryKey: ['intake-list', ...scope] });
    await cache.invalidateQueries({ queryKey: ['intake-detail', ...scope] });
    await cache.invalidateQueries({ queryKey: ['intake-evidence', ...scope] });
    await cache.invalidateQueries({ queryKey: ['intake-export-history', ...scope] });
  };
  const run = async (operation: () => Promise<void>) => {
    setBusy(true); setError('');
    try { await operation(); await refresh(); } catch (e) { setError(message(e)); }
    finally { setBusy(false); }
  };
  const create = () => run(async () => {
    const result = (await api.post<{ data: Submission }>(base, {
      request_id: requestId.current, branch_id: auth.branchId, brand_id: auth.brandId, text, classification,
    }, config())).data.data;
    requestId.current = crypto.randomUUID(); setSelected(result.id); setText('');
  });
  const act = (action: string) => run(async () => {
    if (!detail.data) return;
    const posting = action === 'accounting_confirm'
      ? postingMode === 'existing' ? { existing_entry_number: entryNumber.trim() }
        : { lines: postingLines.map(line => ({ ...line, debit_amount: line.debit_amount || '0', credit_amount: line.credit_amount || '0' })) }
      : undefined;
    await api.post(`${base}/${selected}/actions`, { action, expected_version: detail.data.submission.version,
      reason, duplicate_resolution: duplicateResolution,
      ...(['save_draft', 'submit', 'admin_confirm', 'accounting_confirm', 'resubmit'].includes(action)
        ? { classification: action === 'accounting_confirm' ? { ...classification, account_code: '' } : classification } : {}),
      ...(['save_draft', 'submit', 'resubmit'].includes(action) ? { text } : {}),
      ...(posting ? { posting } : {}),
    }, config());
  });
  const download = (blob: Blob, name: string) => {
    const url = URL.createObjectURL(blob); const link = document.createElement('a');
    link.href = url; link.download = name; link.click(); setTimeout(() => URL.revokeObjectURL(url), 1000);
  };
  const exportRows = (items: { id: string; expected_version: number }[]) => run(async () => {
    const orderedItems = [...items].sort((a, b) => a.id.localeCompare(b.id));
    const signature = JSON.stringify(orderedItems);
    if (exportRequest.current?.signature !== signature) exportRequest.current = { signature, id: crypto.randomUUID() };
    const result = await api.post(`${base}/exports`, { request_id: exportRequest.current.id, items: orderedItems }, { ...config(), responseType: 'blob' });
    download(result.data, `intake-${result.headers['x-intake-export-id'] ?? exportRequest.current.id}.csv`);
    setChecked({});
  });
  const exportOne = () => {
    const item = detail.data?.submission;
    if (item) void exportRows([{ id: item.id, expected_version: item.version }]);
  };

  if (!authorized) return <p className="p-6">ไม่มีสิทธิ์ใช้งานส่วนรับข้อมูล กรุณาติดต่อผู้ดูแลบริษัท</p>;
  const row = detail.data?.submission;
  const mine = row?.submitted_by === auth.user?.id;
  return <div className="space-y-5">
    <header><h1 className="text-2xl font-semibold">ค่าใช้จ่ายและเอกสาร</h1>
      <p className="mt-1 text-sm text-muted-foreground">{context.data?.company.name ?? auth.companyId} · {context.data?.brand?.name ?? 'ไม่ระบุแบรนด์'} · {context.data?.branch?.name ?? 'ส่วนกลางตามสิทธิ์'}</p></header>
    <div className="rounded-xl border bg-blue-50 p-4 text-sm text-blue-950">ร้านและแอดมินบันทึกและตรวจข้อมูลเท่านั้น ฝ่ายบัญชีเลือกคู่บัญชีก่อนยืนยันลงสมุดรายวัน หรืออ้างอิงรายการเดิม ไม่มีการสร้างรายการจ่ายเงิน ปรับสต๊อก หรือยื่นภาษีอัตโนมัติ</div>
    {(error || list.error || detail.error) && <div role="alert" className="rounded-lg border border-red-300 p-3 text-red-700">{error || message(list.error ?? detail.error)}<Button variant="outline" onClick={() => void refresh()} className="ml-3">โหลดใหม่</Button></div>}
    <div className="grid gap-5 lg:grid-cols-[320px_1fr]">
      <section className="space-y-3 rounded-xl border p-4"><div className="flex justify-between"><h2 className="font-semibold">รายการ หน้า {page + 1}</h2>
        {has('intake.submit') && <Button size="sm" disabled={busy} onClick={() => { setSelected(null); setText(''); setUploads([]); setClassification(blank()); requestId.current = crypto.randomUUID(); setError(''); }}>เพิ่มค่าใช้จ่าย / เอกสาร</Button>}</div>
        <select aria-label="กรองสถานะ" className="h-10 w-full rounded-md border bg-background px-2" value={state} onChange={e => { setState(e.target.value); setPage(0); setChecked({}); }}>
          <option value="">ทุกสถานะ</option>{Object.entries(labels).map(([id, name]) => <option value={id} key={id}>{name}</option>)}
        </select>
        {list.isLoading && <p>กำลังโหลด…</p>}{list.data?.length === 0 && <p className="text-sm text-muted-foreground">ยังไม่มีรายการในขอบเขตนี้</p>}
        {has('intake.accounting.review') && Object.keys(checked).length > 0 && <Button disabled={busy} onClick={() => exportRows(Object.entries(checked).map(([id, version]) => ({ id, expected_version: version })))}>ส่งออกที่เลือก ({Object.keys(checked).length})</Button>}
        <div className="max-h-[650px] space-y-2 overflow-auto">{list.data?.map(item => <div key={item.id} className="flex items-start gap-2">
          {item.status === 'accounting_confirmed' && has('intake.accounting.review') && <input type="checkbox" aria-label={`เลือก ${item.classification.description} เพื่อส่งออก`} disabled={busy}
            checked={checked[item.id] !== undefined} onChange={e => setChecked(previous => { const next = { ...previous }; if (e.target.checked) next[item.id] = item.version; else delete next[item.id]; return next; })} className="mt-4" />}
          <button disabled={busy} onClick={() => { if (selected !== item.id) setUploads([]); setSelected(item.id); setError(''); }}
          className={`w-full rounded-lg border p-3 text-left ${selected === item.id ? 'border-blue-500 bg-blue-50' : ''}`}>
          <div className="font-medium">{item.classification.description}</div><div className="text-sm">{item.classification.total_amount} บาท · {labels[item.status]}</div>
          <div className="mt-1 break-all text-xs text-muted-foreground">{item.id}</div></button></div>)}</div>
        <div className="flex justify-between gap-2"><Button variant="outline" disabled={busy || page === 0} onClick={() => { setPage(page - 1); setChecked({}); }}>ก่อนหน้า</Button><Button variant="outline" disabled={busy || (list.data?.length ?? 0) < 50} onClick={() => { setPage(page + 1); setChecked({}); }}>ถัดไป</Button></div>
        {has('intake.accounting.review') && <details className="border-t pt-3"><summary>ชุดส่งออกของฉันล่าสุด</summary>
          <p className="my-2 text-xs text-muted-foreground">CSV เป็นสำเนาข้อมูล การลงบัญชีดูจากเลขสมุดรายวันในแต่ละรายการ</p>
          {history.error && <p role="alert" className="text-sm">โหลดประวัติส่งออกไม่สำเร็จ</p>}
          {history.data?.map(batch => <Button key={batch.id} variant="outline" disabled={busy} className="my-1 h-auto w-full whitespace-normal text-left" onClick={() => run(async () => {
            const result = await api.get(`${base}/exports/${batch.id}`, { ...config(), responseType: 'blob' });
            download(result.data, `intake-${batch.id}.csv`);
          })}>{new Date(batch.created_at).toLocaleString('th-TH', { timeZone: 'Asia/Bangkok' })} · {batch.item_count} รายการ</Button>)}
        </details>}
      </section>
      <section className="space-y-4 rounded-xl border p-5">
        {!selected ? <><h2 className="text-lg font-semibold">บันทึกค่าใช้จ่าย / รับเอกสาร</h2>
          <label className="grid gap-1 text-sm">ข้อความต้นฉบับ<textarea className="min-h-24 rounded-md border p-3" value={text} onChange={e => setText(e.target.value)} maxLength={10000} /></label>
          <ClassificationFields value={classification} set={setClassification} />
          <p className="text-sm text-muted-foreground">บันทึกร่างก่อน แล้วแนบรูปให้ครบก่อนกดส่งตรวจ ร่างจะเห็นเฉพาะผู้สร้าง</p>
          <Button disabled={busy || !has('intake.submit') || !text.trim() || !classification.description.trim()} onClick={create}>บันทึกร่างค่าใช้จ่าย / เอกสาร</Button>
        </> : detail.isLoading ? <p>กำลังเปิดรายการ…</p> : row && detail.data && <>
          <div><h2 className="text-lg font-semibold">{labels[row.status]}</h2><p className="break-all text-xs text-muted-foreground">{row.id} · ฉบับ {row.version}</p></div>
          {mine && ['draft', 'submitter_action'].includes(row.status) ? <label className="grid gap-1 text-sm">ข้อความรายการ<textarea className="min-h-24 rounded-md border p-3" disabled={busy} value={text} maxLength={10000} onChange={e => setText(e.target.value)} /></label> : <p className="whitespace-pre-wrap rounded-lg bg-muted p-3">{row.original_text}</p>}
          {detail.data.possible_duplicates.length > 0 && <div className="rounded-lg border border-amber-300 bg-amber-50 p-3 text-sm">รายการที่อาจซ้ำ {detail.data.possible_duplicates.length} รายการ
            {detail.data.possible_duplicates.map(item => <p key={item.id}>{item.classification.description} · {item.classification.total_amount} · {item.id}</p>)}</div>}
          <fieldset disabled={busy || !((row.status === 'admin_pending' && has('intake.admin.review')) || (['draft', 'submitter_action'].includes(row.status) && mine) || (row.status === 'accounting_pending' && has('intake.accounting.review')))}>
            <ClassificationFields value={classification} set={setClassification} accounting={has('intake.accounting.review')}
              hideAccountCode={row.status === 'accounting_pending'}
              businessLocked={row.status === 'accounting_pending' || row.status === 'accounting_confirmed'} />
          </fieldset>
          {row.status === 'accounting_pending' && has('intake.accounting.review') && <fieldset disabled={busy || !canPost || mine} className="space-y-3 rounded-lg border p-3">
            <legend>รายการบัญชี</legend>
            {!canPost && <p role="alert">บัญชีนี้ยังไม่มีสิทธิ์ดูหรือสร้างสมุดรายวัน ไม่เพิ่มสิทธิ์ให้อัตโนมัติ</p>}
            <label className="grid gap-1 text-sm">วิธีลงบัญชี<select value={postingMode} onChange={e => setPostingMode(e.target.value as 'new' | 'existing')} className="h-10 rounded-md border bg-background px-3">
              {classification.category !== 'supporting_document' && <option value="new">ลงสมุดรายวันใหม่</option>}
              <option value="existing">อ้างอิงสมุดรายวันที่ลงไว้แล้ว — ไม่ลงยอดซ้ำ</option>
            </select></label>
            {postingMode === 'existing' ? <label className="grid gap-1 text-sm">เลขที่สมุดรายวันเดิม<Input value={entryNumber} onChange={e => setEntryNumber(e.target.value)} maxLength={30} placeholder="เลขเอกสารในหน้าบัญชี" /></label> : <>
              <p className="text-sm">เลือกคู่บัญชีจริง ยอดเดบิตและเครดิตต้องเท่ากับยอดรวม {classification.total_amount} บาท แยกภาษีด้วยคู่บัญชีที่ตรวจแล้ว ระบบไม่เดาบัญชีจากสถานะชำระ</p>
              {accounts.error && <p role="alert">โหลดผังบัญชีไม่สำเร็จ</p>}
              {postingLines.map((line, index) => <div className="grid gap-2 sm:grid-cols-[2fr_1fr_1fr_auto]" key={index}>
                <label className="text-sm">บัญชี {index + 1}<select aria-label={`บัญชีบรรทัด ${index + 1}`} className="h-10 w-full rounded-md border bg-background px-2" value={line.account_id}
                  onChange={e => setPostingLines(lines => lines.map((item, i) => i === index ? { ...item, account_id: e.target.value } : item))}>
                  <option value="">เลือกบัญชี</option>{accounts.data?.filter(a => a.is_active && !a.is_header).map(a => <option key={a.id} value={a.id}>{a.code} · {a.name}</option>)}
                </select></label>
                {(['debit_amount', 'credit_amount'] as const).map(side => <label key={side} className="text-sm">{side === 'debit_amount' ? 'เดบิต' : 'เครดิต'}<Input inputMode="decimal" value={line[side]} onChange={e => setPostingLines(lines => lines.map((item, i) => i === index ? { ...item, [side]: e.target.value } : item))} /></label>)}
                <Button variant="outline" disabled={postingLines.length <= 2} onClick={() => setPostingLines(lines => lines.filter((_, i) => i !== index))}>ลบ</Button>
              </div>)}
              <Button variant="outline" disabled={postingLines.length >= 50} onClick={() => setPostingLines(lines => [...lines, { account_id: '', debit_amount: '', credit_amount: '' }])}>เพิ่มบรรทัดบัญชี</Button>
            </>}
          </fieldset>}
          {detail.data.accounting_entry && <div className="rounded-lg border p-3">
            <p>สมุดรายวัน {detail.data.accounting_entry.number} · {detail.data.accounting_entry.is_reversed ? 'กลับรายการแล้ว' : detail.data.accounting_entry.is_posted ? 'ลงบัญชีแล้ว' : 'ยังไม่ลงบัญชี'}</p>
            <p className="text-sm">{detail.data.accounting_entry.mode === 'linked_existing' ? 'อ้างอิงรายการเดิม ไม่สร้างยอดใหม่' : 'ลงจากรายการ Intake นี้'} · แก้ไขบัญชีผ่านการกลับรายการในหน้าบัญชีเดิม ไม่แก้หรือลบต้นฉบับ</p>
            {has('accounting.report.view') && <a href="/accounting" className="underline">เปิดหน้าบัญชี</a>}
          </div>}
          {detail.data.payable ? <div className="rounded-lg border p-3 text-sm">
            <p>เจ้าหนี้ {detail.data.payable.number} · {detail.data.payable.status}</p>
            <p>ยอดตัดหนี้จริง {detail.data.payable.allocated_amount} · WHT {detail.data.payable.wht_amount} · จ่ายสุทธิ {detail.data.payable.net_paid} · ค้าง {detail.data.payable.remaining_amount} บาท</p>
            <Link className="underline" to="/payable">เปิดเจ้าหนี้ การจ่าย และหนังสือรับรองเดิม</Link>
            {(has('accounting.tax.view') || has('accounting.report.view') || has('system.company.edit')) && <Link className="ml-3 underline" to="/tax-center">เปิดทะเบียนภาษีเดิม</Link>}
          </div> : row.status === 'accounting_confirmed' && classification.category === 'expense' && detail.data.accounting_entry?.mode === 'posted' && has('intake.accounting.review') && has('accounting.payment.create') && has('accounting.payment.view') && has('inventory.purchase.view') && <Button variant="outline" onClick={() => setLinkOpen(true)}>เชื่อมค่าใช้จ่ายกับเจ้าหนี้</Button>}
          <CreateInvoiceDialog open={linkOpen} onOpenChange={setLinkOpen} onSuccess={refresh}
            intakeSource={{ id: row.id, subtotal: classification.subtotal, vat_amount: classification.vat_amount, occurred_on: classification.occurred_on, document_number: classification.document_number, input_vat_claimable: classification.vat_treatment === 'claimable' }} />
          {row.status === 'accounting_confirmed' && !detail.data.accounting_entry && <p role="note">รายการยืนยันเดิมยังไม่มีหลักฐานเชื่อมสมุดรายวัน ระบบไม่ลงบัญชีย้อนหลังให้อัตโนมัติ</p>}
          <label className="grid gap-1 text-sm">เหตุผล / ข้อมูลที่ขอเพิ่ม / เหตุผลกรณีไม่มีหลักฐาน<Input value={reason} onChange={e => setReason(e.target.value)} maxLength={1000} /></label>
          {row.status === 'admin_pending' && has('intake.admin.review') && <label className="grid gap-1 text-sm">เหตุผลยืนยันกรณีพบรายการคล้ายซ้ำ<Input value={duplicateResolution} onChange={e => setDuplicateResolution(e.target.value)} maxLength={1000} /></label>}
          <div className="flex flex-wrap gap-2">
            {row.status === 'admin_pending' && has('intake.admin.review') && <><Button disabled={busy || mine} onClick={() => act('admin_confirm')}>แอดมินยืนยัน</Button><Button variant="outline" disabled={busy || !reason.trim()} onClick={() => act('admin_return')}>ขอข้อมูลเพิ่ม</Button><Button variant="outline" disabled={busy || !reason.trim()} onClick={() => act('reject')}>ปฏิเสธ</Button></>}
            {row.status === 'accounting_pending' && has('intake.accounting.review') && <><Button disabled={busy || mine || !canPost || (postingMode === 'existing' ? !entryNumber.trim() : accounts.isLoading || !!accounts.error || postingLines.some(line => !line.account_id))} onClick={() => act('accounting_confirm')}>{postingMode === 'existing' ? 'ยืนยันอ้างอิงสมุดรายวันเดิม' : 'ยืนยันและลงบัญชี'}</Button><Button variant="outline" disabled={busy || !reason.trim()} onClick={() => act('accounting_return')}>ส่งกลับแอดมิน</Button></>}
            {['draft', 'submitter_action'].includes(row.status) && mine && <>
              <Button variant="outline" disabled={busy} onClick={() => act('save_draft')}>บันทึกการแก้ไข</Button>
              <Button disabled={busy || uploads.length > 0 || evidence.isLoading || !!evidence.error} onClick={() => act(row.status === 'draft' ? 'submit' : 'resubmit')}>ส่งให้แอดมินตรวจและล็อกข้อมูล</Button>
            </>}
            {['draft', 'admin_pending', 'submitter_action'].includes(row.status) && mine && <Button variant="outline" disabled={busy} onClick={() => act('cancel')}>ยกเลิก</Button>}
            {row.status === 'accounting_confirmed' && has('intake.accounting.review') && <Button disabled={busy} onClick={exportOne}>ส่งออก CSV รายการนี้</Button>}
          </div>
          <div className="space-y-2 border-t pt-4"><h3 className="font-medium">หลักฐาน</h3>
            {evidence.error && <p role="alert">โหลดหลักฐานไม่สำเร็จ</p>}
            {evidence.data?.map((item, index) => <Button key={item.id} variant="outline" disabled={busy} onClick={() => run(async () => {
              const result = await api.get(`${base}/${row.id}/evidence/${item.id}`, { ...config(), responseType: 'blob' });
              download(result.data, `${item.id}.${item.media_type === 'image/png' ? 'png' : 'jpg'}`);
            })}>ดาวน์โหลดหลักฐาน {index + 1}</Button>)}
            {mine && has('intake.submit') && ['draft', 'submitter_action'].includes(row.status) && <>
              <Input type="file" multiple accept="image/png,image/jpeg" disabled={busy} onChange={e => {
                const files = Array.from(e.target.files ?? []);
                if (files.some(file => file.size > 5 * 1024 * 1024 || !['image/png', 'image/jpeg'].includes(file.type))) {
                  setError('เลือกรูป PNG/JPEG ขนาดไม่เกิน 5 MB ต่อรูป'); e.target.value = ''; return;
                }
                if (files.length + (evidence.data?.length ?? 0) > 10) {
                  setError('แนบหลักฐานได้ไม่เกิน 10 รูปต่อรายการ'); e.target.value = ''; return;
                }
                setUploads(files.map(file => ({ file, id: crypto.randomUUID(), submissionId: row.id }))); setError('');
              }} />
              {uploads.map(upload => <p key={upload.id} className="text-sm">รอแนบ: {upload.file.name}</p>)}
              <Button variant="outline" disabled={busy || uploads.length === 0} onClick={() => run(async () => {
                await api.post(`${base}/${row.id}/actions`, { action: 'save_draft', expected_version: row.version,
                  classification, text, reason }, config());
                for (const upload of uploads) {
                  if (upload.submissionId !== row.id) throw new Error('submission_changed');
                  const form = new FormData(); form.append('file', upload.file);
                  try {
                    await api.post(`${base}/${row.id}/evidence`, form, { ...config(), params: { request_id: upload.id } });
                  } catch (uploadError) {
                    const code = (uploadError as { response?: { data?: { detail?: { code?: string } } } }).response?.data?.detail?.code;
                    if (code === 'evidence_already_attached') {
                      setUploads(remaining => remaining.filter(item => item.id !== upload.id));
                      continue;
                    }
                    await refresh();
                    throw uploadError;
                  }
                  setUploads(remaining => remaining.filter(item => item.id !== upload.id));
                }
              })}>แนบรูปที่เลือก {uploads.length > 0 ? `(${uploads.length})` : ''}</Button>
              <p className="text-sm text-muted-foreground">แนบรูปให้ครบก่อนกดส่งตรวจ หากไม่มีหลักฐานต้องระบุเหตุผล ร่างยังไม่อยู่ในคิวแอดมิน</p>
            </>}
          </div>
          <details className="border-t pt-3"><summary>ประวัติ {detail.data.events.length} เหตุการณ์</summary>
            {detail.data.events.map(event => <div key={event.version} className="border-b py-2 text-sm">ฉบับ {event.version} · {event.action}<p>{event.reason}</p><p className="text-xs text-muted-foreground">{event.actor_id} · {new Date(event.created_at).toLocaleString('th-TH', { timeZone: 'Asia/Bangkok' })}</p>{event.snapshot.evidence_manifest && <p>หลักฐานในรอบส่งนี้ {event.snapshot.evidence_manifest.length} ไฟล์</p>}</div>)}
          </details>
        </>}
      </section>
    </div>
  </div>;
}
