/* ============================================================
   Notati Prototype — Admin views
   - AdminDashboard:    overview stats + recent inbox + recent notes
   - ContentInbox:      table of all uploaded files, filter + download
   - UploadNoteModal:   per-submission, attach PDF + metadata
   - NotesManager:      list/edit/delete published Notes
   - UsersList:         registered users table
   All persist via NotatiStore.
   ============================================================ */

const { useState: useStateAd, useMemo: useMemoAd, useEffect: useEffectAd, useRef: useRefAd } = React;

const COLLEGES_AD = [
  'College of Arts',
  'College of Applied Studies',
  'College of Business Administration',
  'College of Engineering',
  'College of Health and Sport Sciences',
  'College of Information Technology',
  'College of Law',
  'College of Science'
];

const PRICES = [
  { val: 0, lbl: 'Free' },
  ...Array.from({ length: 20 }, (_, i) => {
    const v = (i + 1) * 0.5;
    return { val: v, lbl: `${v % 1 === 0 ? v : v} BD` };
  })
];

function fmtPrice(price) {
  const p = price != null ? Number(price) : 0;
  return p === 0 ? 'Free' : `BD ${p.toFixed(3)}`;
}

/* ---------- shared lookup ---------- */
function uploaderOf(upload, users) {
  return users.find(u => u.id === upload.userId) || { name: 'Unknown', email: '-' };
}

/* ============================================================
   Admin Dashboard
   ============================================================ */
function AdminDashboard({ user, onNav }) {
  const [users,   setUsers]   = useStateAd([]);
  const [uploads, setUploads] = useStateAd([]);
  const [notes,   setNotes]   = useStateAd([]);
  const [loading, setLoading] = useStateAd(true);

  function loadAll() {
    return Promise.all([NotatiAPI.getUsers(), NotatiAPI.getUploads(), NotatiAPI.getNotes()])
      .then(([u, up, n]) => { setUsers(u); setUploads(up); setNotes(n); setLoading(false); })
      .catch(() => setLoading(false));
  }

  useEffectAd(() => { loadAll(); }, []);
  useEffectAd(() => {
    window.addEventListener('focus', loadAll);
    return () => window.removeEventListener('focus', loadAll);
  }, []);

  const pending   = uploads.filter(u => u.status === 'pending');
  const reviewed  = uploads.filter(u => u.status === 'approved');
  const customers = users.filter(u => u.role === 'customer');
  const recentInbox = uploads.slice(0, 5);
  const recentNotes = notes.slice(0, 3);

  return (
    <div>
      <div className="page-head">
        <div className="ttl">
          <h1>Hey {user.name.split(' ')[0]}, here's the room.</h1>
          <p className="sub">A quick read on the inbox, the library, and who's joined this week. Anything pending is yours to turn around.</p>
        </div>
        <div className="actions">
          <button className="btn btn-outline" onClick={() => onNav('inbox')}>
            Open inbox <Icons.ArrowRight size={16}/>
          </button>
          <button className="btn btn-primary" onClick={() => onNav('notes')}>
            Manage notes <Icons.Notes size={16}/>
          </button>
        </div>
      </div>

      {/* Stats */}
      {loading ? <PageLoader variant="stats" rows={4}/> : (
        <div className="stats fade-in">
          <Stat hero label="Pending reviews"
                num={pending.length}
                delta={{ dir: pending.length > 0 ? 'up' : '', text: pending.length > 0 ? `${pending.length} need your eyes` : 'All clear · nice work' }}
                icon="Clock"
                onClick={() => onNav('inbox')} navLabel="Open inbox"/>
          <Stat tone="walnut" label="Total uploads" num={uploads.length}
                delta={{ text: `${reviewed.length} reviewed · ${pending.length} pending` }}
                icon="Inbox"
                onClick={() => onNav('inbox')} navLabel="View all uploads"/>
          <Stat tone="sage" label="Published notes" num={notes.length}
                delta={{ text: notes.length > 0 ? `${notes.length} in the library` : 'Nothing published yet' }}
                icon="Notes"
                onClick={() => onNav('notes')} navLabel="Manage notes"/>
          <Stat tone="amber" label="Registered users" num={users.length}
                delta={{ text: `${customers.length} students` }}
                icon="Users"
                onClick={() => onNav('users')} navLabel="View users"/>
        </div>
      )}

      {/* Recent inbox + recent notes */}
      <div className="grid-2">
        <section className="panel">
          <div className="panel-head">
            <h3>Recent submissions</h3>
            <span className="sub">Latest five files from students</span>
            <button className="btn btn-ghost btn-sm" onClick={() => onNav('inbox')} style={{ marginLeft: 'auto' }}>
              View all <Icons.ArrowRight size={14}/>
            </button>
          </div>
          <div className="panel-body flush">
            {loading ? <PageLoader variant="table" rows={4}/> : recentInbox.length === 0 ? (
              <div style={{ padding: 30 }}>
                <EmptyState title="Nothing to review yet"
                            message="When students upload slides, decks, or scans, they land here."/>
              </div>
            ) : (
              <div className="scroll-table fade-in">
                <table className="tbl">
                  <thead>
                    <tr>
                      <th>File</th>
                      <th>From</th>
                      <th>When</th>
                      <th>Status</th>
                    </tr>
                  </thead>
                  <tbody>
                    {recentInbox.map(up => {
                      const who = uploaderOf(up, users);
                      return (
                        <tr key={up.id} style={{ cursor: 'pointer' }} onClick={() => onNav('inbox')}>
                          <td data-l="File">
                            <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
                              <FileTypeChip type={up.fileType}/>
                              <div className="name-cell">
                                <span className="nm">{up.title}</span>
                                <span className="em">{up.fileName}</span>
                              </div>
                            </div>
                          </td>
                          <td data-l="From">
                            <div className="uploader-cell">
                              <span className="avatar-sm">{who.name.charAt(0)}</span>
                              <div className="meta">
                                <span className="nm">{who.name}</span>
                                <span className="em">{who.email}</span>
                              </div>
                            </div>
                          </td>
                          <td data-l="When" style={{ whiteSpace: 'nowrap' }}>{fmtRelative(up.uploadedAt)}</td>
                          <td data-l="Status"><StatusBadge status={up.status}/></td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </section>

        <section className="panel">
          <div className="panel-head" style={{ borderBottomColor: 'var(--border-2)' }}>
            <h3>Latest notes</h3>
            <button className="btn btn-ghost btn-sm" onClick={() => onNav('notes')} style={{ marginLeft: 'auto' }}>
              All notes <Icons.ArrowRight size={14}/>
            </button>
          </div>
          <div className="panel-body" style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
            {loading ? <PageLoader rows={3}/> : recentNotes.length === 0 ? (
              <EmptyState title="No notes yet" message="Publish your first Note from any pending submission."/>
            ) : recentNotes.map(n => (
              <div key={n.id} className="note-list-card fade-in">
                <div className="nlc-head">
                  <span className="tag tag-walnut" style={{ fontSize: 11 }}>{n.courseName}</span>
                  {n.chapterNumber && <span className="tag tag-soft" style={{ fontSize: 11 }}>Ch.{n.chapterNumber}</span>}
                  {(!n.price || Number(n.price) === 0)
                    ? <span className="tag tag-soft" style={{ fontSize: 10 }}>Free</span>
                    : <span className="tag tag-bark" style={{ fontSize: 10 }}>BD {Number(n.price).toFixed(3)}</span>}
                  <span style={{ marginLeft: 'auto', font: 'var(--type-caption)', fontStyle: 'normal', fontSize: 11, color: 'var(--fg-3)' }}>
                    {fmtRelative(n.publishedAt)}
                  </span>
                </div>
                <div className="nlc-title">{n.title}</div>
                <div className="nlc-meta">
                  {n.college}{n.chapterTitle ? ` · ${n.chapterTitle}` : ''}
                </div>
              </div>
            ))}
          </div>
        </section>
      </div>
    </div>
  );
}

/* ============================================================
   Content Inbox — all uploaded files with filter + download + review action
   ============================================================ */
function ContentInbox({ user, onPublish, topbarSearch }) {
  const { toast } = useToast();
  const [users,   setUsers]   = useStateAd([]);
  const [uploads, setUploads] = useStateAd([]);
  const [loading, setLoading] = useStateAd(true);
  const [q, setQ] = useStateAd('');
  const [filter, setFilter] = useStateAd('all');

  useEffectAd(() => { setQ(topbarSearch || ''); }, [topbarSearch]);
  const [typeFilter, setTypeFilter] = useStateAd('all');
  const [collegeFilter, setCollegeFilter] = useStateAd('all');
  const [confirmDel, setConfirmDel]           = useStateAd(null);
  const [viewFilesUpload, setViewFilesUpload] = useStateAd(null);
  const [timerUpload, setTimerUpload]         = useStateAd(null);

  function refresh() {
    Promise.all([NotatiAPI.getUploads(), NotatiAPI.getUsers()])
      .then(([up, u]) => { setUploads(up); setUsers(u); setLoading(false); })
      .catch(() => setLoading(false));
  }

  useEffectAd(() => { refresh(); }, []);

  async function handleDelete(up) {
    try {
      await NotatiAPI.deleteUpload(up.id);
      toast.success('Deleted', `"${up.title}" removed.`);
      setConfirmDel(null);
      refresh();
    } catch(e) {
      toast.error('Could not delete', e.message);
    }
  }

  const filtered = useMemoAd(() => {
    const ql = q.trim().toLowerCase();
    return uploads.filter(up => {
      if (filter !== 'all' && up.status !== filter) return false;
      if (typeFilter !== 'all' && up.fileType !== typeFilter) return false;
      if (collegeFilter !== 'all' && up.college !== collegeFilter) return false;
      if (!ql) return true;
      const who = uploaderOf(up, users);
      return [up.title, up.college, up.courseName, up.chapterTitle, up.fileName, who.name, who.email].some(s => (s || '').toLowerCase().includes(ql));
    });
  }, [uploads, q, filter, typeFilter, collegeFilter, users]);

  function handlePreview(up) {
    if (!up.fileUrl) { toast.error('No file', 'This upload has no attached file.'); return; }
    NotatiAPI.previewUploadFile(up.id)
      .catch(e => toast.error('Preview failed', e.message));
  }

  function handleDownload(up) {
    if (!up.fileUrl) { toast.error('No file', 'This upload has no attached file.'); return; }
    NotatiAPI.downloadUploadFile(up.id, up.fileName || up.title)
      .catch(e => toast.error('Download failed', e.message));
  }

  return (
    <div>
      <div className="page-head">
        <div className="ttl">
          <h1>Content inbox</h1>
          <p className="sub">Every file students have submitted, oldest pending first. Open one to publish a Note back.</p>
        </div>
      </div>

      <section className="panel">
        <div className="panel-head" style={{ flexWrap: 'wrap', gap: 12 }}>
          <div className="filters" style={{ margin: 0 }}>
            {['all', 'pending', 'approved'].map(k => (
              <button key={k} className={`btn btn-sm ${filter === k ? 'btn-primary' : 'btn-soft'}`}
                      onClick={() => setFilter(k)} style={{ borderRadius: 'var(--r-pill)' }}>
                {{ all: 'All', pending: 'Pending', approved: 'Approved' }[k]}
                <span style={{ opacity: .6, marginLeft: 4 }}>
                  {k === 'all' ? uploads.length : uploads.filter(u => u.status === k).length}
                </span>
              </button>
            ))}
          </div>

          <div className="filter-bar">
            <select className="filter-select" value={collegeFilter} onChange={(e) => setCollegeFilter(e.target.value)}>
              <option value="all">All colleges</option>
              {COLLEGES_AD.map(c => <option key={c} value={c}>{c}</option>)}
            </select>
            <select className="filter-select" value={typeFilter} onChange={(e) => setTypeFilter(e.target.value)}>
              <option value="all">All types</option>
              <option value="pdf">PDF</option>
              <option value="docx">DOCX</option>
              <option value="pptx">PPTX</option>
            </select>
            <div className="search-mini" style={{ minWidth: 240 }}>
              <Icons.Search size={16} style={{ color: 'var(--fg-3)' }}/>
              <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search filename, title, student…"/>
            </div>
          </div>
        </div>

        <div className="panel-body flush">
          {loading ? <PageLoader variant="table" rows={5}/> : filtered.length === 0 ? (
            <div style={{ padding: 30 }}>
              <EmptyState title="No submissions match these filters"
                          message="Try clearing the search or switching to All to see everything."/>
            </div>
          ) : (
            <div className="scroll-table fade-in">
              <table className="tbl">
                <thead>
                  <tr>
                    <th>Submission</th>
                    <th>Uploader</th>
                    <th>Type</th>
                    <th>Uploaded</th>
                    <th>Auto-delete</th>
                    <th>Status</th>
                    <th className="r">Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {filtered.map(up => {
                    const who = uploaderOf(up, users);
                    return (
                      <tr key={up.id}>
                        <td data-l="Submission">
                          <div className="name-cell" style={{ maxWidth: 300 }}>
                            <span className="nm">{up.title}</span>
                            <span className="em">{metaJoin(up.fileName, fmtSize(up.sizeKB))}</span>
                          </div>
                        </td>
                        <td data-l="Uploader">
                          <div className="uploader-cell">
                            <span className="avatar-sm">{who.name.charAt(0)}</span>
                            <div className="meta">
                              <span className="nm">{who.name}</span>
                              <span className="em">{who.email}</span>
                            </div>
                          </div>
                        </td>
                        <td data-l="Type"><FileTypeChip type={up.fileType}/></td>
                        <td data-l="Uploaded" style={{ whiteSpace: 'nowrap' }}>{fmtDate(up.uploadedAt)}</td>
                        <td data-l="Auto-delete" style={{ whiteSpace: 'nowrap' }}>
                          {(() => {
                            const rem = Math.ceil((new Date(up.autoDeleteAt) - Date.now()) / 86400000);
                            const color = rem <= 7 ? 'var(--notati-crimson)' : rem <= 14 ? '#d97706' : 'var(--fg-3)';
                            return (
                              <span style={{ font: 'var(--type-caption)', color, display: 'flex', alignItems: 'center', gap: 4 }}>
                                <Icons.Clock size={13}/>
                                {rem <= 0 ? 'Expiring soon' : `${rem}d`}
                              </span>
                            );
                          })()}
                        </td>
                        <td data-l="Status">
                          {up.fileCount === 0 && !up.fileUrl ? (
                            <span className="tag" title="The student's file never reached us — nothing here can be published"
                                  style={{ background: 'rgba(176, 58, 58, .14)',
                                         color: 'var(--notati-crimson)', whiteSpace: 'nowrap' }}>
                              No file
                            </span>
                          ) : <StatusBadge status={up.status}/>}
                        </td>
                        <td className="r" data-l="Actions">
                          <div className="row-actions">
                            {up.fileUrl ? (<>
                              <button className="btn btn-ghost btn-sm" onClick={() => handlePreview(up)} title="Preview file">
                                <Icons.Eye size={15}/>
                              </button>
                              <button className="btn btn-ghost btn-sm" onClick={() => handleDownload(up)} title="Download original">
                                <Icons.Download size={15}/>
                              </button>
                            </>) : (
                              <button className="btn btn-soft btn-sm" onClick={() => setViewFilesUpload(up)}
                                      disabled={up.fileCount === 0}
                                      title={up.fileCount === 0
                                              ? 'Nothing was attached to this submission'
                                              : 'View submitted files'}>
                                <Icons.File size={13}/> Files
                                {up.fileCount > 1 && <span style={{ opacity: .7 }}> ({up.fileCount})</span>}
                              </button>
                            )}
                            {up.status === 'pending'
                              ? <button className="btn btn-primary btn-sm" onClick={() => onPublish(up)}>
                                  Publish note <Icons.ArrowRight size={14}/>
                                </button>
                              : <button className="btn btn-soft btn-sm" onClick={() => onPublish(up)}>
                                  <Icons.Edit size={14}/> Update
                                </button>}
                            <button className="btn btn-ghost btn-sm" title="Set auto-delete timer" onClick={() => setTimerUpload(up)}>
                              <Icons.Clock size={15}/>
                            </button>
                            <button className="btn btn-danger btn-sm" title="Delete" onClick={() => setConfirmDel(up)}>
                              <Icons.Trash size={15}/>
                            </button>
                          </div>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </div>
      </section>

      <Modal open={!!confirmDel} onClose={() => setConfirmDel(null)}
             title="Delete this submission?"
             subtitle="The file record will be removed. This cannot be undone."
             footer={<>
               <button className="btn btn-ghost" onClick={() => setConfirmDel(null)}>Cancel</button>
               <button className="btn btn-primary"
                       style={{ background: 'var(--notati-crimson)', borderColor: 'var(--notati-crimson)' }}
                       onClick={() => handleDelete(confirmDel)}>
                 <Icons.Trash size={15}/> Delete
               </button>
             </>}>
        {confirmDel && (
          <div style={{ display: 'flex', alignItems: 'center', gap: 14 }}>
            <FileTypeChip type={confirmDel.fileType}/>
            <div>
              <div style={{ font: 'var(--type-h3)', color: 'var(--fg-1)' }}>{confirmDel.title}</div>
              <div style={{ font: 'var(--type-caption)', fontStyle: 'normal', fontSize: 12, color: 'var(--fg-3)' }}>
                {confirmDel.fileName} · {confirmDel.userEmail}
              </div>
            </div>
          </div>
        )}
      </Modal>

      <ViewUploadFilesModal
        open={!!viewFilesUpload}
        upload={viewFilesUpload}
        onClose={() => setViewFilesUpload(null)}/>

      <SetTimerModal
        open={!!timerUpload}
        upload={timerUpload}
        onClose={() => setTimerUpload(null)}
        onSaved={updated => setUploads(prev => prev.map(u => u.id === updated.id ? updated : u))}/>
    </div>
  );
}

/* ============================================================
   SetTimerModal — admin sets or extends the auto-delete timer for an upload
   ============================================================ */
function SetTimerModal({ open, upload, onClose, onSaved }) {
  const { toast } = useToast();
  const [saving, setSaving] = useStateAd(false);
  const [days, setDays] = useStateAd('');

  function daysRemaining(upload) {
    if (!upload) return null;
    const d = new Date(upload.autoDeleteAt) - Date.now();
    return Math.ceil(d / 86400000);
  }

  async function handleSet(daysFromNow) {
    setSaving(true);
    try {
      const dt = new Date(Date.now() + daysFromNow * 86400000).toISOString();
      const updated = await NotatiAPI.setUploadTimer(upload.id, dt);
      toast.success('Timer updated', `Auto-delete set to ${daysFromNow} days from now.`);
      onSaved(updated);
      onClose();
    } catch(e) {
      toast.error('Failed', e.message);
    } finally {
      setSaving(false);
    }
  }

  async function handleReset() {
    setSaving(true);
    try {
      const updated = await NotatiAPI.setUploadTimer(upload.id, null);
      toast.success('Reset', 'Timer reset to default (45 days from upload date).');
      onSaved(updated);
      onClose();
    } catch(e) {
      toast.error('Failed', e.message);
    } finally {
      setSaving(false);
    }
  }

  const rem = upload ? daysRemaining(upload) : null;

  return (
    <Modal open={open} onClose={onClose} title="Set auto-delete timer"
           subtitle={upload ? `"${upload.title}" · currently deletes in ${rem != null ? rem + ' day' + (rem !== 1 ? 's' : '') : '…'}` : ''}>
      <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
        <p style={{ margin: 0, font: 'var(--type-caption)', color: 'var(--fg-3)' }}>
          Choose how many days from <strong>now</strong> before this submission is automatically deleted:
        </p>
        <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
          {[15, 30, 45, 60, 90].map(d => (
            <button key={d} className="btn btn-soft btn-sm" disabled={saving}
                    onClick={() => handleSet(d)}>
              {d} days
            </button>
          ))}
        </div>
        <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
          <input type="number" min="1" max="365" placeholder="Custom days"
                 className="form-input" style={{ width: 130 }}
                 value={days} onChange={e => setDays(e.target.value)}/>
          <button className="btn btn-primary btn-sm" disabled={saving || !days || Number(days) < 1}
                  onClick={() => handleSet(Number(days))}>
            Set
          </button>
        </div>
        <div style={{ borderTop: '1px solid var(--border)', paddingTop: 10, marginTop: 4 }}>
          <button className="btn btn-ghost btn-sm" disabled={saving} onClick={handleReset}>
            Reset to default (45 days from upload date)
          </button>
        </div>
      </div>
    </Modal>
  );
}

/* ============================================================
   ViewUploadFilesModal — admin views files attached to a student submission
   ============================================================ */
function ViewUploadFilesModal({ open, upload, onClose }) {
  const { toast } = useToast();
  const [files, setFiles]   = useStateAd([]);
  const [loading, setLoading] = useStateAd(false);

  useEffectAd(() => {
    if (!open || !upload) return;
    setLoading(true);
    NotatiAPI.getUploadFiles(upload.id)
      .then(f => { setFiles(f); setLoading(false); })
      .catch(e => { toast.error('Could not load files', e.message); setLoading(false); });
  }, [open, upload]);

  function download(f) {
    NotatiAPI.downloadUploadFileById(f.id, f.label || 'file')
      .catch(e => toast.error('Download failed', e.message));
  }

  if (!open || !upload) return null;
  return (
    <Modal open={open} onClose={onClose}
           title="Submitted files"
           subtitle={`${upload.title} · ${upload.userEmail}`}
           footer={<button className="btn btn-ghost" onClick={onClose}>Close</button>}>
      {loading ? <PageLoader rows={3}/> : files.length === 0 ? (
        <div style={{ padding: '24px 0', textAlign: 'center', color: 'var(--fg-3)', fontSize: 13 }}>
          <strong style={{ color: 'var(--notati-crimson)' }}>Nothing was attached to this submission.</strong>
          <div style={{ marginTop: 6, color: 'var(--fg-2)', textAlign: 'left', lineHeight: 1.7 }}>
            The student filled in the form but their file never reached our storage —
            usually because it was larger than we can accept. There is nothing here to
            publish. Email them and ask for the file again, or for a smaller version.
          </div>
        </div>
      ) : files.map((f, i) => {
        const ext = f.file ? (String(f.file).split('.').pop() || '').toLowerCase() : '';
        return (
          <div key={f.id} style={{
            display: 'flex', alignItems: 'center', gap: 12,
            padding: '10px 12px', marginBottom: 8, borderRadius: 'var(--r-5)',
            border: '1px solid var(--border-1)', background: 'var(--bg-section)'
          }}>
            <FileTypeChip type={ext || 'pdf'}/>
            <span style={{ flex: 1, fontSize: 13, color: 'var(--fg-1)', fontWeight: 500 }}>
              {f.label || (f.file ? String(f.file).split('/').pop() : '') || `File ${i + 1}`}
            </span>
            <button className="btn btn-soft btn-sm" onClick={() => download(f)}>
              <Icons.Download size={13}/> Download
            </button>
          </div>
        );
      })}
    </Modal>
  );
}

/* ============================================================
   Upload-Note modal — admin attaches a PDF + metadata to a submission
   ============================================================ */
function UploadNoteModal({ open, onClose, upload, user, onPublished, existingNote }) {
  const { toast } = useToast();
  const [title, setTitle]               = useStateAd('');
  const [college, setCollege]           = useStateAd('');
  const [courseName, setCourseName]     = useStateAd('');
  const [chapterNumber, setChapterNumber] = useStateAd('');
  const [chapterTitle, setChapterTitle] = useStateAd('');
  const [price, setPrice]               = useStateAd(0);
  const [tags, setTags]                 = useStateAd('');
  const [description, setDescription]   = useStateAd('');
  const [busy, setBusy]                 = useStateAd(false);
  const [err, setErr]                   = useStateAd('');
  // When editing, whether to email the chapter's owners about the update.
  const [notifyOwners, setNotifyOwners] = useStateAd(true);
  // Who the update email would reach: this semester's owners of this chapter.
  // Loaded up front so the admin decides with the number in front of them.
  const [audience, setAudience] = useStateAd(null);

  // Multi-file state
  const [existingFiles,  setExistingFiles]  = useStateAd([]);   // NoteFile records
  const [pendingFiles,   setPendingFiles]   = useStateAd([]);   // {tmpId, label, file}
  const [deletedFileIds, setDeletedFileIds] = useStateAd(() => new Set());
  const [pickingForIdx,  setPickingForIdx]  = useStateAd(null);
  const { useRef: useRefAd } = React;
  const fileInputRef = useRefAd();

  useEffectAd(() => {
    if (!open) return;
    setExistingFiles([]); setPendingFiles([]); setDeletedFileIds(new Set()); setErr('');
    setNotifyOwners(true);
    setAudience(null);
    if (existingNote) {
      setTitle(existingNote.title);
      setCollege(existingNote.college || '');
      setCourseName(existingNote.courseName || '');
      setChapterNumber(existingNote.chapterNumber || '');
      setChapterTitle(existingNote.chapterTitle || '');
      setPrice(existingNote.price != null ? Number(existingNote.price) : 0);
      setTags(existingNote.tags.join(', '));
      setDescription(existingNote.description);
      if (existingNote._numId) {
        NotatiAPI.getNoteFiles(existingNote._numId)
          .then(setExistingFiles).catch(() => {});
        NotatiAPI.getChapterUpdateAudience(existingNote._numId)
          .then(setAudience).catch(() => {});
      }
    } else {
      setTitle(upload && upload.chapterTitle ? upload.chapterTitle : '');
      setCollege(upload ? upload.college || '' : '');
      setCourseName(upload ? upload.courseName || '' : '');
      setChapterNumber(upload ? upload.chapterNumber || '' : '');
      setChapterTitle(upload ? upload.chapterTitle || '' : '');
      setPrice(0); setTags('');
      setDescription(upload ? upload.description || '' : '');
    }
  }, [open, upload, existingNote]);

  function addPendingFile() {
    setPendingFiles(prev => [...prev, { tmpId: Date.now(), label: '', file: null }]);
  }

  function removePending(idx) {
    setPendingFiles(prev => prev.filter((_, i) => i !== idx));
  }

  function updatePendingLabel(idx, val) {
    setPendingFiles(prev => prev.map((pf, i) => i === idx ? { ...pf, label: val } : pf));
  }

  function openFilePicker(idx) {
    setPickingForIdx(idx);
    if (fileInputRef.current) { fileInputRef.current.value = ''; fileInputRef.current.click(); }
  }

  function handleFilePicked(e) {
    const f = e.target.files && e.target.files[0];
    if (!f || pickingForIdx === null) return;
    setPendingFiles(prev => prev.map((pf, i) => i === pickingForIdx ? { ...pf, file: f } : pf));
    setPickingForIdx(null);
  }

  function markDeleted(id) {
    setDeletedFileIds(prev => { const s = new Set(prev); s.add(id); return s; });
  }

  async function publish() {
    if (!college)                     { setErr('Please select a college.'); return; }
    if (!courseName.trim())           { setErr('Course name is required.'); return; }
    if (!String(chapterNumber).trim()){ setErr('Chapter number is required.'); return; }
    if (!chapterTitle.trim())         { setErr('Chapter title is required.'); return; }
    if (!description.trim())          { setErr('Description is required.'); return; }
    setBusy(true); setErr('');
    try {
      const course = await NotatiAPI.findOrCreateCourse(courseName.trim(), college);
      let savedNote;
      if (existingNote) {
        savedNote = await NotatiAPI.updateNote(existingNote._numId, {
          course: course.id, chapter_number: Number(chapterNumber),
          chapter_title: chapterTitle.trim(), description: description.trim(),
          price: Number(price),
        });
        toast.success('Note updated', `Ch.${chapterNumber} is live.`);
      } else {
        const fd = new FormData();
        fd.append('course', course.id);
        fd.append('chapter_number', chapterNumber);
        fd.append('chapter_title', chapterTitle.trim());
        fd.append('description', description.trim());
        fd.append('price', price);
        savedNote = await NotatiAPI.createNote(fd);
        if (upload && upload.id) {
          await NotatiAPI.updateUpload(upload.id, { status: 'approved', note: savedNote._numId });
        }
        if (upload && upload.userId) {
          await NotatiAPI.grantAccess(upload.userId, savedNote._numId).catch(() => {});
        }
        toast.success('Note published', `Ch.${chapterNumber} is live in the library.`);
      }
      // Delete removed files
      for (const id of deletedFileIds) {
        await NotatiAPI.deleteNoteFile(id).catch(() => {});
      }
      // Upload pending files
      const kept = existingFiles.filter(f => !deletedFileIds.has(f.id)).length;
      let order = kept;
      for (const pf of pendingFiles) {
        if (!pf.file) continue;
        await NotatiAPI.addNoteFile(savedNote._numId, pf.file, pf.label, order);
        order++;
      }
      // Best-effort: tell the chapter's owners it was updated. The save already
      // succeeded, so a notify failure must not surface as a save error.
      if (existingNote && notifyOwners) {
        try {
          const res = await NotatiAPI.notifyChapterUpdate(savedNote._numId);
          if (res && res.count > 0) {
            toast.success('Owners notified',
              `Emailed ${res.count} student${res.count === 1 ? '' : 's'} in ${res.semester || 'this semester'} about the update.`);
          }
        } catch (_) { /* ignore — the update itself is saved */ }
      }
      onPublished && onPublished();
      onClose();
    } catch (e2) {
      let msg = e2.message;
      if (msg.includes('unique set') || msg.includes('chapter_number')) {
        msg = 'A note for this course and chapter number already exists. Go to Notes Manager to edit or delete it first, then try again.';
      }
      setErr(msg);
    } finally {
      setBusy(false);
    }
  }

  const visibleExisting = existingFiles.filter(f => !deletedFileIds.has(f.id));
  const totalFiles = visibleExisting.length + pendingFiles.filter(pf => pf.file).length;

  if (!open) return null;
  return (
    <Modal open={open} onClose={onClose} size="lg"
           title={existingNote ? 'Edit published note' : 'Publish note for this submission'}
           subtitle={upload
             ? `Linked to: ${upload.title} · ${upload.fileName}`
             : 'Standalone note, not linked to a specific submission.'}
           footer={<>
             <button className="btn btn-ghost" onClick={onClose}>Cancel</button>
             <button className="btn btn-primary" onClick={publish} disabled={busy}>
               {busy ? 'Saving...' : (existingNote ? 'Save changes' : 'Publish note')}
               {!busy && <Icons.Check size={16}/>}
             </button>
           </>}>

      <div className="field">
        <label>Note title</label>
        <input value={title} onChange={(e) => setTitle(e.target.value)}
               placeholder="e.g. Motivation, in plain English"/>
        <div className="hint">Sentence case · keep it conversational, like a friend's lecture recap.</div>
      </div>
      <div className="field-row">
        <div className="field">
          <label>College</label>
          <select value={college} onChange={(e) => setCollege(e.target.value)}>
            <option value="">Select college…</option>
            {COLLEGES_AD.map(c => <option key={c} value={c}>{c}</option>)}
          </select>
        </div>
        <div className="field">
          <label>Course name</label>
          <input value={courseName} onChange={(e) => setCourseName(e.target.value)}
                 placeholder="e.g. MGMT 233, ACC112"/>
        </div>
      </div>
      <div className="field-row">
        <div className="field">
          <label>Chapter number</label>
          <input value={chapterNumber} onChange={(e) => setChapterNumber(e.target.value)}
                 placeholder="e.g. 4"/>
        </div>
        <div className="field">
          <label>Chapter title</label>
          <input value={chapterTitle} onChange={(e) => setChapterTitle(e.target.value)}
                 placeholder="e.g. Motivation Theories"/>
        </div>
      </div>
      <div className="field">
        <label>Access &amp; price</label>
        <select value={price} onChange={(e) => setPrice(Number(e.target.value))}>
          {PRICES.map(p => <option key={p.val} value={p.val}>{p.lbl}</option>)}
        </select>
        <div className="hint">
          Free means all students can read without paying. Paid means the student must contact you via BenefitPay first.
        </div>
      </div>
      <div className="field">
        <label>Tags <span style={{ opacity: .5, textTransform: 'none', letterSpacing: 0 }}>(comma-separated)</span></label>
        <input value={tags} onChange={(e) => setTags(e.target.value)} placeholder="Management, Chapter 4, Motivation"/>
      </div>
      <div className="field">
        <label>Description <span style={{ color: 'var(--notati-crimson)' }}>*</span></label>
        <textarea value={description} onChange={(e) => setDescription(e.target.value)}
                  placeholder="One or two sentences on what the student gets out of these notes." required/>
      </div>

      {/* ── Files section ── */}
      <div style={{ marginTop: 4 }}>
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: 8 }}>
          <label style={{ font: 'var(--type-label)', letterSpacing: '.08em', textTransform: 'uppercase',
                          color: 'var(--fg-3)', margin: 0 }}>
            Files {totalFiles > 0 && <span style={{ color: 'var(--notati-walnut)', marginLeft: 4 }}>{totalFiles}</span>}
          </label>
          <button type="button" className="btn btn-soft btn-sm" onClick={addPendingFile}>
            <Icons.Plus size={13}/> Add a file
          </button>
        </div>

        {/* Existing NoteFile records */}
        {visibleExisting.map(ef => (
          <div key={ef.id} style={{
            display: 'flex', alignItems: 'center', gap: 10,
            padding: '8px 12px', marginBottom: 6, borderRadius: 'var(--r-5)',
            border: '1px solid var(--border-1)', background: 'var(--bg-section)'
          }}>
            <FileTypeChip type="pdf"/>
            <span style={{ flex: 1, fontSize: 13, color: 'var(--fg-1)', fontWeight: 500 }}>
              {ef.label || (ef.file ? String(ef.file).split('/').pop() : '') || 'File'}
            </span>
            {/* Through our server, never straight to Cloudinary: this account
                refuses direct PDF links, which answer with an empty 401 that
                Safari shows as a blank white page. */}
            {ef.preview ? (
              <a href={NotatiAPI.apiUrl(ef.preview)} target="_blank" rel="noopener noreferrer"
                 className="btn btn-ghost btn-sm" title="Open this file">
                <Icons.Eye size={13}/>
              </a>
            ) : ef.id ? (
              <button type="button" className="btn btn-ghost btn-sm" title="Open this file"
                      onClick={() => NotatiAPI.previewNoteFileById(ef.id)
                        .catch(e => toast.error('Could not open the file', e.message))}>
                <Icons.Eye size={13}/>
              </button>
            ) : null}
            <button type="button" className="btn btn-danger btn-sm" title="Remove"
                    onClick={() => markDeleted(ef.id)}>
              <Icons.Trash size={13}/>
            </button>
          </div>
        ))}

        {/* Pending (new) files */}
        {pendingFiles.map((pf, idx) => (
          <div key={pf.tmpId} style={{
            display: 'flex', alignItems: 'center', gap: 8,
            padding: '8px 10px', marginBottom: 6, borderRadius: 'var(--r-5)',
            border: '1px solid var(--border-2)', background: 'var(--bg-card)'
          }}>
            {pf.file
              ? <FileTypeChip type={(pf.file.name.split('.').pop() || '').toLowerCase()}/>
              : <div style={{ width: 28, height: 28, borderRadius: 'var(--r-3)', flexShrink: 0,
                               background: 'var(--bg-card-2)', border: '1px dashed var(--border-1)' }}/>}
            <input
              value={pf.label}
              onChange={e => updatePendingLabel(idx, e.target.value)}
              placeholder="Label (e.g. Lecture Notes, Q&A)"
              style={{ flex: 1, padding: '4px 8px', border: '1px solid var(--border-1)',
                       borderRadius: 'var(--r-3)', font: 'var(--type-body)', fontSize: 13,
                       background: 'var(--bg-card)', color: 'var(--fg-1)' }}/>
            {pf.file ? (
              <span style={{ fontSize: 12, color: 'var(--fg-3)', whiteSpace: 'nowrap',
                             maxWidth: 160, overflow: 'hidden', textOverflow: 'ellipsis' }}>
                {pf.file.name}
              </span>
            ) : (
              <button type="button" className="btn btn-soft btn-sm"
                      onClick={() => openFilePicker(idx)}>
                Pick file
              </button>
            )}
            {pf.file && (
              <button type="button" className="btn btn-ghost btn-sm"
                      onClick={() => openFilePicker(idx)} title="Replace file">
                <Icons.Edit size={12}/>
              </button>
            )}
            <button type="button" className="btn btn-ghost btn-sm"
                    onClick={() => removePending(idx)} title="Remove">
              <Icons.Close size={13}/>
            </button>
          </div>
        ))}

        {visibleExisting.length === 0 && pendingFiles.length === 0 && (
          <div style={{ padding: '14px 16px', borderRadius: 'var(--r-5)', textAlign: 'center',
                        border: '1px dashed var(--border-1)', color: 'var(--fg-3)', fontSize: 13 }}>
            No files yet. Click "Add a file" to attach PDFs.
          </div>
        )}

        {/* Hidden file input shared by all pending rows */}
        <input ref={fileInputRef} type="file"
               accept=".pdf,.pptx,.docx,application/pdf"
               onChange={handleFilePicked} style={{ display: 'none' }}/>

        {existingNote && (
          <label style={{ display: 'flex', alignItems: 'flex-start', gap: 10, marginTop: 18,
                          padding: '12px 14px', border: '1px solid var(--border-2)',
                          borderRadius: 'var(--r-5)', cursor: 'pointer' }}>
            <input type="checkbox" checked={notifyOwners}
                   onChange={(e) => setNotifyOwners(e.target.checked)}
                   style={{ marginTop: 2, flexShrink: 0 }}/>
            <span style={{ fontSize: 13, color: 'var(--fg-2)', lineHeight: 1.5 }}>
              Email this semester's owners of this chapter that it's been updated, with a nudge
              to use the new version. Uncheck for small fixes (price, typo) you don't want to announce.
              {audience && (
                <strong style={{ display: 'block', marginTop: 4, color: 'var(--fg-1)' }}>
                  {audience.count === 0
                    ? `Nobody owns this chapter in ${audience.semester || 'the current semester'} yet — no email will be sent.`
                    : `${audience.count} student${audience.count === 1 ? '' : 's'} in ${audience.semester || 'the current semester'} will get it.`}
                  <span style={{ fontWeight: 400, color: 'var(--fg-3)' }}>
                    {' '}Students who bought it in an earlier semester are left alone.
                  </span>
                </strong>
              )}
            </span>
          </label>
        )}
      </div>

      {err ? <div className="err" style={{ marginTop: 12 }}>{err}</div> : null}
    </Modal>
  );
}

/* ============================================================
   Notes Manager — list / edit / delete published notes
   ============================================================ */
function NotesManager({ user, onEdit, onAddNew, topbarSearch }) {
  const { toast } = useToast();
  const [notes, setNotes] = useStateAd([]);
  const [loading, setLoading] = useStateAd(true);
  const [q, setQ] = useStateAd('');
  const [collegeFilter, setCollegeFilter] = useStateAd('all');
  const [priceFilter, setPriceFilter] = useStateAd('all');
  const [sortBy, setSortBy] = useStateAd('course');
  const [confirmDel, setConfirmDel] = useStateAd(null);

  useEffectAd(() => { setQ(topbarSearch || ''); }, [topbarSearch]);

  function refresh() {
    NotatiAPI.getNotes()
      .then(n => { setNotes(n); setLoading(false); })
      .catch(() => setLoading(false));
  }
  useEffectAd(() => { refresh(); }, []);

  const filtered = useMemoAd(() => {
    const ql = q.trim().toLowerCase();
    const rows = notes.filter(n => {
      if (collegeFilter !== 'all' && n.college !== collegeFilter) return false;
      if (priceFilter === 'free' && (n.price && Number(n.price) > 0)) return false;
      if (priceFilter === 'paid' && (!n.price || Number(n.price) === 0)) return false;
      if (!ql) return true;
      return [n.title, n.college, n.courseName, n.chapterTitle, n.description].some(s => (s || '').toLowerCase().includes(ql));
    });
    const stamp = n => new Date(n.updatedAt || n.publishedAt).getTime() || 0;
    if (sortBy === 'updated')   return rows.slice().sort((a, b) => stamp(b) - stamp(a));
    if (sortBy === 'published') return rows.slice().sort((a, b) =>
      (new Date(b.publishedAt).getTime() || 0) - (new Date(a.publishedAt).getTime() || 0));
    return rows;   // the server's own order: course, then chapter number
  }, [q, notes, collegeFilter, priceFilter, sortBy]);

  async function doDelete() {
    if (!confirmDel) return;
    try {
      await NotatiAPI.deleteNote(confirmDel._numId);
      toast.success('Note removed', `Ch.${confirmDel.chapterNumber} is no longer published.`);
      setConfirmDel(null);
      refresh();
    } catch(e2) {
      toast.error('Could not delete', e2.message);
    }
  }

  function preview(n) {
    const files = n.files || [];
    if (files.length === 0) { toast.info('No file', 'No PDF is attached to this note yet.'); return; }
    const f = files[0];
    if (f.id) NotatiAPI.previewNoteFileById(f.id).catch(e => toast.error('Preview failed', e.message));
    else NotatiAPI.previewNoteFile(n._numId).catch(e => toast.error('Preview failed', e.message));
  }

  return (
    <div>
      <div className="page-head">
        <div className="ttl">
          <h1>Published notes</h1>
          <p className="sub">Everything you've shipped to the library. Edit metadata, swap the PDF, or pull it offline when something changes.</p>
        </div>
        <div className="actions">
          <button className="btn btn-primary" onClick={onAddNew}>
            <Icons.Plus size={16}/> New note
          </button>
        </div>
      </div>

      <section className="panel">
        <div className="panel-head" style={{ flexWrap: 'wrap', gap: 12 }}>
          <h3>{filtered.length} notes</h3>
          <div className="filter-bar">
            <select className="filter-select" value={collegeFilter} onChange={(e) => setCollegeFilter(e.target.value)}>
              <option value="all">All colleges</option>
              {COLLEGES_AD.map(c => <option key={c} value={c}>{c}</option>)}
            </select>
            <select className="filter-select" value={sortBy} onChange={(e) => setSortBy(e.target.value)}
                    title="Order the list">
              <option value="course">By course</option>
              <option value="updated">Recently updated</option>
              <option value="published">Recently published</option>
            </select>
            <select className="filter-select" value={priceFilter} onChange={(e) => setPriceFilter(e.target.value)}>
              <option value="all">All prices</option>
              <option value="free">Free</option>
              <option value="paid">Paid</option>
            </select>
            <div className="search-mini" style={{ minWidth: 240 }}>
              <Icons.Search size={16} style={{ color: 'var(--fg-3)' }}/>
              <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search by title, course, chapter…"/>
            </div>
          </div>
        </div>
        <div className="panel-body flush">
          {loading ? <PageLoader variant="table" rows={5}/> : filtered.length === 0 ? (
            <div style={{ padding: 30 }}>
              <EmptyState title="No notes match that search"
                          message="Try a broader term, or hit New note to publish something fresh."
                          action={<button className="btn btn-primary" onClick={onAddNew}>
                                    <Icons.Plus size={16}/> New note
                                  </button>}/>
            </div>
          ) : (
            <div className="scroll-table fade-in">
              <table className="tbl">
                <thead>
                  <tr>
                    <th>Note</th>
                    <th>College · Course</th>
                    <th>Price</th>
                    <th>Tags</th>
                    <th title="When this chapter last changed — a new file, an edited title, a price">Updated</th>
                    <th>Published</th>
                    <th className="r">Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {filtered.map(n => (
                    <tr key={n.id}>
                      <td data-l="Note">
                        <div className="name-cell" style={{ maxWidth: 300 }}>
                          <span className="nm">Chapter {n.chapterNumber}: {n.title}</span>
                          {n.files && n.files.length > 0 && (
                            <span className="em">{n.files.length} file{n.files.length === 1 ? '' : 's'}</span>
                          )}
                        </div>
                      </td>
                      <td data-l="College · Course">
                        <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
                          <span style={{ font: 'var(--type-caption)', fontStyle: 'normal', fontSize: 12, color: 'var(--fg-3)' }}>{n.college}</span>
                          <span className="tag tag-walnut">{n.courseName}</span>
                        </div>
                      </td>
                      <td data-l="Price">
                        <span className={`tag ${!n.price || n.price === 0 ? 'tag-soft' : 'tag-bark'}`}
                              style={{ fontWeight: 700 }}>
                          {fmtPrice(n.price)}
                        </span>
                      </td>
                      <td data-l="Tags">
                        <div style={{ display: 'flex', gap: 4, flexWrap: 'wrap' }}>
                          {n.tags.slice(0, 3).map(t => <span key={t} className="tag tag-soft">{t}</span>)}
                          {n.tags.length > 3 ? <span style={{ font: 'var(--type-caption)', fontStyle: 'normal', fontSize: 12, color: 'var(--fg-3)' }}>+{n.tags.length - 3}</span> : null}
                        </div>
                      </td>
                      {/* Only worth calling out when it differs from the publish
                          date — otherwise the chapter is simply as first published. */}
                      <td data-l="Updated" style={{ whiteSpace: 'nowrap' }}>
                        {n.updatedAt && fmtDate(n.updatedAt) !== fmtDate(n.publishedAt) ? (
                          <span style={{ fontWeight: 600, color: 'var(--fg-1)' }}
                                title={new Date(n.updatedAt).toLocaleString()}>
                            {fmtRelative(n.updatedAt)}
                          </span>
                        ) : (
                          <span style={{ color: 'var(--fg-3)' }}>—</span>
                        )}
                      </td>
                      <td data-l="Published" style={{ whiteSpace: 'nowrap' }}>{fmtDate(n.publishedAt)}</td>
                      <td className="r" data-l="Actions">
                        <div className="row-actions">
                          <button className="btn btn-ghost btn-sm" title="Preview" onClick={() => preview(n)}>
                            <Icons.Eye size={15}/>
                          </button>
                          <button className="btn btn-ghost btn-sm" title="Edit" onClick={() => onEdit(n)}>
                          <Icons.Edit size={15}/>
                        </button>
                        <button className="btn btn-danger btn-sm" title="Delete" onClick={() => setConfirmDel(n)}>
                          <Icons.Trash size={15}/>
                        </button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            </div>
          )}
        </div>
      </section>

      <Modal open={!!confirmDel} onClose={() => setConfirmDel(null)}
             title="Pull this note offline?"
             subtitle="Students will no longer see it in the library. The original submission goes back to pending."
             footer={<>
               <button className="btn btn-ghost" onClick={() => setConfirmDel(null)}>Keep it</button>
               <button className="btn btn-primary" style={{ background: 'var(--notati-crimson)', borderColor: 'var(--notati-crimson)' }}
                       onClick={doDelete}>
                 <Icons.Trash size={15}/> Delete note
               </button>
             </>}>
        {confirmDel ? (
          <div style={{ display: 'flex', alignItems: 'center', gap: 14 }}>
            <FileTypeChip type="pdf"/>
            <div>
              <div style={{ font: 'var(--type-h3)', color: 'var(--fg-1)' }}>{confirmDel.title}</div>
              <div style={{ font: 'var(--type-caption)', fontStyle: 'normal', fontSize: 12, color: 'var(--fg-3)' }}>
                {confirmDel.courseName} · Ch.{confirmDel.chapterNumber} · published {fmtDate(confirmDel.publishedAt)}
              </div>
            </div>
          </div>
        ) : null}
      </Modal>
    </div>
  );
}

/* ============================================================
   Users List
   ============================================================ */
/* ── Send email modal ────────────────────────────────────────────────────────── */
function SendEmailModal({ user, onClose }) {
  const { toast } = useToast();
  const [subject, setSubject] = useStateAd('');
  const [message, setMessage] = useStateAd('');
  const [busy,    setBusy]    = useStateAd(false);

  if (!user) return null;

  async function send(e) {
    e.preventDefault();
    if (!subject.trim() || !message.trim()) return;
    const targetUser = user;
    const s = subject.trim();
    const m = message.trim();
    onClose();
    try {
      await NotatiAPI.sendEmail(targetUser.id, s, m);
      toast.success('Email sent.', `Message delivered to ${targetUser.name}.`);
    } catch (err) {
      toast.error('Could not send', err.message);
    }
  }

  return (
    <div className="modal-overlay" onClick={onClose}>
      <div className="modal-card" style={{ maxWidth: 540 }} onClick={e => e.stopPropagation()}>
        <div className="modal-head">
          <div>
            <div className="modal-title">Send email</div>
            <div className="modal-sub">To: <strong>{user.name}</strong> &middot; <span style={{ color: 'var(--fg-3)' }}>{user.email}</span></div>
          </div>
          <button className="btn-close" onClick={onClose}><Icons.Close size={18}/></button>
        </div>

        <form className="modal-body" onSubmit={send} style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
          <div className="field">
            <label>Subject</label>
            <input autoFocus value={subject} onChange={e => setSubject(e.target.value)}
                   placeholder="e.g. Your upload has been reviewed" required/>
          </div>
          <div className="field">
            <label>Message</label>
            <textarea value={message} onChange={e => setMessage(e.target.value)}
                      placeholder="Write your message here…" required
                      style={{ minHeight: 180, resize: 'vertical', fontFamily: 'inherit', fontSize: 14, lineHeight: 1.7 }}/>
          </div>
          <div style={{ display: 'flex', gap: 10, justifyContent: 'flex-end' }}>
            <button type="button" className="btn btn-outline" onClick={onClose}>Cancel</button>
            <button type="submit" className="btn btn-primary" disabled={busy || !subject.trim() || !message.trim()}>
              {busy ? 'Sending…' : 'Send email'}
              {!busy && <Icons.ArrowRight size={15}/>}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}

/* ── Broadcast email modal (to all students) ─────────────────────────────────── */
function BroadcastEmailModal({ studentCount, onClose }) {
  const { toast } = useToast();
  const [subject, setSubject] = useStateAd('');
  const [message, setMessage] = useStateAd('');
  const [busy,    setBusy]    = useStateAd(false);

  async function send(e) {
    e.preventDefault();
    if (!subject.trim() || !message.trim()) return;
    setBusy(true);
    const s = subject.trim();
    const m = message.trim();
    try {
      const res = await NotatiAPI.broadcastEmail(s, m);
      onClose();
      toast.success('Broadcast sent.', (res && res.detail) || `Delivered to ${studentCount} students.`);
    } catch (err) {
      setBusy(false);
      toast.error('Could not send', err.message);
    }
  }

  return (
    <div className="modal-overlay" onClick={onClose}>
      <div className="modal-card" style={{ maxWidth: 540 }} onClick={e => e.stopPropagation()}>
        <div className="modal-head">
          <div>
            <div className="modal-title">Email all students</div>
            <div className="modal-sub">
              This goes to <strong>{studentCount} {studentCount === 1 ? 'student' : 'students'}</strong>
              <span style={{ color: 'var(--fg-3)' }}> · everyone with a verified account</span>
            </div>
          </div>
          <button className="btn-close" onClick={onClose}><Icons.Close size={18}/></button>
        </div>

        <form className="modal-body" onSubmit={send} style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
          <div className="field">
            <label>Subject</label>
            <input autoFocus value={subject} onChange={e => setSubject(e.target.value)}
                   placeholder="e.g. New chapters just landed in the library" required/>
          </div>
          <div className="field">
            <label>Message</label>
            <textarea value={message} onChange={e => setMessage(e.target.value)}
                      placeholder="Write your announcement here…" required
                      style={{ minHeight: 180, resize: 'vertical', fontFamily: 'inherit', fontSize: 14, lineHeight: 1.7 }}/>
          </div>
          <div style={{ display: 'flex', gap: 10, justifyContent: 'flex-end', alignItems: 'center' }}>
            <button type="button" className="btn btn-outline" onClick={onClose} disabled={busy}>Cancel</button>
            <button type="submit" className="btn btn-primary" disabled={busy || !subject.trim() || !message.trim()}>
              {busy ? 'Sending…' : `Send to ${studentCount}`}
              {!busy && <Icons.ArrowRight size={15}/>}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}

const ORDER_STATUS_STYLE = {
  pending:   { background: 'var(--notati-bark, #8a6d3b)', color: 'var(--notati-paper)' },
  paid:      { background: 'var(--notati-forest)',        color: 'var(--notati-paper)' },
  cancelled: { background: 'var(--bg-card-2)',            color: 'var(--fg-3)' },
};

/* ============================================================
   One student's page — opened by clicking their row in Users
   ============================================================ */
function UserPageFact({ label, children }) {
  return (
    <div style={{ minWidth: 0 }}>
      <div style={{ fontSize: 11, color: 'var(--fg-3)', fontWeight: 600,
                    textTransform: 'uppercase', letterSpacing: '.06em', marginBottom: 3 }}>
        {label}
      </div>
      <div style={{ fontSize: 14, color: 'var(--fg-1)', overflowWrap: 'anywhere' }}>
        {children || <span style={{ color: 'var(--fg-3)' }}>—</span>}
      </div>
    </div>
  );
}

function UserPageStat({ label, value, sub, color }) {
  return (
    <div style={{ flex: 1, minWidth: 140, background: 'var(--bg-section)',
                  border: '1px solid var(--border-1)', borderRadius: 'var(--r-5)',
                  padding: '14px 16px' }}>
      <div style={{ fontSize: 11, color: 'var(--fg-3)', fontWeight: 600,
                    textTransform: 'uppercase', letterSpacing: '.06em', marginBottom: 6 }}>
        {label}
      </div>
      <div style={{ fontSize: 22, fontWeight: 800, color: color || 'var(--fg-1)', lineHeight: 1 }}>
        {value}
      </div>
      {sub && <div style={{ fontSize: 12, color: 'var(--fg-3)', marginTop: 5 }}>{sub}</div>}
    </div>
  );
}

function UserPageSection({ title, note, children }) {
  return (
    <div style={{ marginTop: 22 }}>
      <div style={{ display: 'flex', alignItems: 'baseline', gap: 8, flexWrap: 'wrap',
                    marginBottom: 10 }}>
        <h4 style={{ margin: 0, font: 'var(--type-h3)', color: 'var(--fg-1)' }}>{title}</h4>
        {note && <span style={{ fontSize: 12, color: 'var(--fg-3)' }}>{note}</span>}
      </div>
      {children}
    </div>
  );
}

function UserDetailModal({ userId, onClose, onEmail }) {
  const [data,    setData]    = useStateAd(null);
  const [loading, setLoading] = useStateAd(true);
  const [error,   setError]   = useStateAd('');

  useEffectAd(() => {
    if (!userId) { setData(null); return; }
    let live = true;
    setLoading(true); setError(''); setData(null);
    NotatiAPI.getUserProfile(userId)
      .then(d => { if (live) setData(d); })
      .catch(e => { if (live) setError(e.message || 'Could not load this student.'); })
      .finally(() => { if (live) setLoading(false); });
    return () => { live = false; };
  }, [userId]);

  const bd = v => `BD ${Number(v || 0).toFixed(3)}`;
  const spend = (data && data.spend) || {};
  const act   = (data && data.activity) || {};

  return (
    <Modal open={!!userId} onClose={onClose} size="lg"
           title={data ? data.name : 'Student'}
           subtitle={data ? `${data.email}${data.role === 'admin' ? ' · Admin' : ''}` : ''}
           footer={data && data.role !== 'admin' && onEmail ? (
             <button className="btn btn-primary" onClick={() => onEmail(data)}>
               <Icons.Mail size={16}/> Send email
             </button>
           ) : null}>
      {loading ? <PageLoader rows={4}/> : error ? (
        <EmptyState title="Could not open this student" message={error}/>
      ) : !data ? null : (
        <div>
          {/* Who they are */}
          <div style={{ display: 'grid', gap: 14, gridTemplateColumns: 'repeat(auto-fit, minmax(150px, 1fr))',
                        background: 'var(--bg-section)', border: '1px solid var(--border-1)',
                        borderRadius: 'var(--r-5)', padding: '14px 16px' }}>
            <UserPageFact label="Email">{data.email}</UserPageFact>
            <UserPageFact label="Phone">{data.phone}</UserPageFact>
            <UserPageFact label="College">{data.college}</UserPageFact>
            <UserPageFact label="Joined">{fmtDate(data.joined_at)}</UserPageFact>
          </div>

          {/* The money */}
          <div style={{ display: 'flex', gap: 12, marginTop: 16, flexWrap: 'wrap' }}>
            <UserPageStat label="Total spent" value={bd(spend.total)}
                       color="var(--notati-walnut)"
                       sub={Number(spend.saved) > 0 ? `${bd(spend.saved)} off list price` : 'after discounts'}/>
            <UserPageStat label="Chapters owned" value={String(spend.paid_chapters || 0)}
                       color="var(--notati-amber)" sub="paid chapters"/>
            <UserPageStat label="Orders" value={String(spend.orders_paid || 0)}
                       color="var(--notati-forest)"
                       sub={spend.orders_pending ? `${spend.orders_pending} still pending` : 'paid'}/>
            <UserPageStat label="Last bought"
                       value={spend.last_purchase ? fmtDate(spend.last_purchase) : '—'}
                       sub={spend.first_purchase ? `first ${fmtDate(spend.first_purchase)}` : 'never bought'}/>
          </div>

          {/* What they own */}
          <UserPageSection title="Chapters owned"
                        note={spend.free_chapters_held
                              ? `paid chapters only · ${spend.free_chapters_held} free chapter${spend.free_chapters_held !== 1 ? 's' : ''} also held`
                              : 'paid chapters only'}>
            {(data.chapters || []).length === 0 ? (
              <p style={{ color: 'var(--fg-3)', fontSize: 13, margin: 0 }}>
                Hasn't bought anything yet.
              </p>
            ) : (
              <div className="scroll-table">
                <table className="tbl">
                  <thead>
                    <tr>
                      <th>Chapter</th>
                      <th>Semester</th>
                      <th>How</th>
                      <th className="r">Paid</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.chapters.map(c => (
                      <tr key={c.id}>
                        <td data-l="Chapter">
                          <span style={{ font: 'var(--type-body-bold)' }}>{c.course_name}</span>
                          {' '}Ch.{c.chapter_number}
                          <span style={{ color: 'var(--fg-3)' }}>: {c.chapter_title}</span>
                        </td>
                        <td data-l="Semester" style={{ whiteSpace: 'nowrap', color: 'var(--fg-2)' }}>
                          {c.semester || '—'}
                        </td>
                        <td data-l="How">
                          <span className={`tag ${c.source === 'hand' ? 'tag-soft' : 'tag-bark'}`}>
                            {c.source === 'hand' ? 'By hand' : 'Bought'}
                          </span>
                        </td>
                        <td className="r" data-l="Paid" style={{ whiteSpace: 'nowrap' }}>
                          {bd(c.paid)}
                          {Number(c.paid) !== Number(c.list_price) && (
                            <div style={{ fontSize: 11, color: 'var(--fg-3)' }}>
                              lists at {bd(c.list_price)}
                            </div>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </UserPageSection>

          {/* Their orders */}
          {(data.orders || []).length > 0 && (
            <UserPageSection title="Orders">
              <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
                {data.orders.map(o => (
                  <div key={o.id} style={{ display: 'flex', justifyContent: 'space-between',
                                           alignItems: 'center', gap: 12, flexWrap: 'wrap',
                                           padding: '8px 12px', background: 'var(--bg-section)',
                                           border: '1px solid var(--border-1)',
                                           borderRadius: 'var(--r-4)', fontSize: 13 }}>
                    <span style={{ color: 'var(--fg-2)' }}>
                      <strong style={{ color: 'var(--fg-1)' }}>#{o.id}</strong>
                      {o.code ? ` · ${o.code}` : ''} · {o.item_count} chapter{o.item_count !== 1 ? 's' : ''}
                      {o.discount_code ? ` · code ${o.discount_code}` : ''}
                      <span style={{ color: 'var(--fg-3)' }}> · {fmtDate(o.paid_at || o.created_at)}</span>
                    </span>
                    <span style={{ display: 'inline-flex', alignItems: 'center', gap: 10,
                                   whiteSpace: 'nowrap' }}>
                      <span style={{ ...ORDER_STATUS_STYLE[o.status], font: 'var(--type-label)', fontSize: 10,
                                     padding: '2px 9px', borderRadius: 'var(--r-pill)',
                                     textTransform: 'uppercase' }}>
                        {o.status}
                      </span>
                      <strong>{bd(o.total)}</strong>
                    </span>
                  </div>
                ))}
              </div>
            </UserPageSection>
          )}

          {/* What they actually read */}
          <UserPageSection title="Activity">
            <p style={{ color: 'var(--fg-2)', fontSize: 13, margin: 0, lineHeight: 1.7 }}>
              Opened <strong>{act.chapters_opened || 0}</strong> chapter{act.chapters_opened !== 1 ? 's' : ''}
              {' '}({act.opens || 0} time{act.opens !== 1 ? 's' : ''} in all)
              {act.previews ? <>, previewed <strong>{act.previews}</strong></> : null}.
              {act.last_seen ? <> Last seen {fmtDate(act.last_seen)}.</> : <> Has never opened a chapter.</>}
              {act.uploads ? <> Sent in <strong>{act.uploads}</strong> upload{act.uploads !== 1 ? 's' : ''}
                {act.uploads_approved ? ` (${act.uploads_approved} published)` : ''}.</> : null}
            </p>
          </UserPageSection>

          {/* Their review */}
          {data.review && (
            <UserPageSection title="Their review"
                          note={data.review.approved ? 'published' : 'waiting for approval'}>
              <blockquote style={{ margin: 0, padding: '10px 14px', fontSize: 13,
                                   borderLeft: '3px solid var(--notati-amber)',
                                   background: 'var(--bg-section)', color: 'var(--fg-2)' }}>
                {data.review.rating ? (
                  <div style={{ color: 'var(--notati-amber)', marginBottom: 4 }}>
                    {'★'.repeat(data.review.rating)}{'☆'.repeat(5 - data.review.rating)}
                  </div>
                ) : null}
                {data.review.text}
                <div style={{ fontSize: 11, color: 'var(--fg-3)', marginTop: 6 }}>
                  {data.review.course ? `${data.review.course} · ` : ''}{fmtDate(data.review.created_at)}
                </div>
              </blockquote>
            </UserPageSection>
          )}
        </div>
      )}
    </Modal>
  );
}

function UsersList({ topbarSearch }) {
  const [users,       setUsers]       = useStateAd([]);
  const [uploads,     setUploads]     = useStateAd([]);
  const [loading,     setLoading]     = useStateAd(true);
  const [q,           setQ]           = useStateAd('');
  const [role,        setRole]        = useStateAd('all');
  const [emailTarget, setEmailTarget] = useStateAd(null);
  const [showBroadcast, setShowBroadcast] = useStateAd(false);
  // Which student's page is open. Held as an id, not the row, so the page
  // always shows what the server says rather than the stale list row.
  const [openUser,    setOpenUser]    = useStateAd(null);
  // Click a column to sort by it; click again to flip the direction. Name
  // ascending is where the list has always opened, so that stays the default.
  const [sortKey, setSortKey] = useStateAd('name');
  const [sortDir, setSortDir] = useStateAd('asc');

  const studentCount = users.filter(u => u.role === 'customer').length;

  useEffectAd(() => { setQ(topbarSearch || ''); }, [topbarSearch]);
  useEffectAd(() => {
    Promise.all([NotatiAPI.getUsers(), NotatiAPI.getUploads()])
      .then(([u, up]) => { setUsers(u); setUploads(up); setLoading(false); })
      .catch(() => setLoading(false));
  }, []);
  const uploadCount = useMemoAd(() => {
    const by = {};
    uploads.forEach(x => { by[x.userId] = (by[x.userId] || 0) + 1; });
    return by;
  }, [uploads]);

  const filtered = useMemoAd(() => {
    const ql = q.trim().toLowerCase();
    const rows = users.filter(u => {
      if (role !== 'all' && u.role !== role) return false;
      if (!ql) return true;
      return [u.name, u.email, u.role].some(s => (s || '').toLowerCase().includes(ql));
    });
    // The whole list is on the page — the endpoint isn't paginated — so sorting
    // here really does order every user, not just the ones currently in view.
    const dir = sortDir === 'asc' ? 1 : -1;
    const joined = u => new Date(u.joinedAt || u.created_at).getTime() || 0;
    const text = v => (v || '').toLowerCase();
    return rows.slice().sort((a, b) => {
      let cmp;
      if (sortKey === 'joined')       cmp = joined(a) - joined(b);
      else if (sortKey === 'uploads') cmp = (uploadCount[a.id] || 0) - (uploadCount[b.id] || 0);
      else if (sortKey === 'email')   cmp = text(a.email).localeCompare(text(b.email));
      else                            cmp = text(a.name).localeCompare(text(b.name));
      // Two people who joined the same day keep a stable, readable order
      // instead of shuffling about every time the list is redrawn.
      return cmp !== 0 ? cmp * dir : text(a.name).localeCompare(text(b.name));
    });
  }, [users, q, role, sortKey, sortDir, uploadCount]);

  function toggleSort(key) {
    if (sortKey === key) { setSortDir(d => (d === 'asc' ? 'desc' : 'asc')); return; }
    setSortKey(key);
    // Open each column the way it is most useful: newest students first,
    // busiest uploaders first, but names from A.
    setSortDir(key === 'joined' || key === 'uploads' ? 'desc' : 'asc');
  }

  const sortArrow = key => (sortKey === key ? (sortDir === 'asc' ? ' ↑' : ' ↓') : '');
  const sortable = (key, extra) => ({
    onClick: () => toggleSort(key),
    title: 'Click to sort',
    style: { cursor: 'pointer', userSelect: 'none',
             color: sortKey === key ? 'var(--fg-1)' : undefined, ...(extra || {}) },
  });

  return (
    <div>
      <div className="page-head">
        <div className="ttl">
          <h1>Registered users</h1>
          <p className="sub">Everyone with a Notati account. Students sign up themselves; admins are seeded.</p>
        </div>
        <div className="actions">
          <button className="btn btn-primary" onClick={() => setShowBroadcast(true)}
                  disabled={studentCount === 0}>
            <Icons.Mail size={16}/> Email all students
            {studentCount > 0 && <span style={{ opacity: .7, marginLeft: 2 }}>({studentCount})</span>}
          </button>
        </div>
      </div>

      <section className="panel">
        <div className="panel-head" style={{ flexWrap: 'wrap', gap: 12 }}>
          <div className="filters" style={{ margin: 0 }}>
            {[
              { id: 'all',      label: 'All',       count: users.length },
              { id: 'customer', label: 'Students',  count: users.filter(u => u.role === 'customer').length },
              { id: 'admin',    label: 'Admins',    count: users.filter(u => u.role === 'admin').length }
            ].map(o => (
              <button key={o.id} className={`btn btn-sm ${role === o.id ? 'btn-primary' : 'btn-soft'}`}
                      onClick={() => setRole(o.id)}>
                {o.label} <span style={{ opacity: .6, marginLeft: 4 }}>{o.count}</span>
              </button>
            ))}
          </div>
          <div className="search-mini" style={{ minWidth: 280, marginLeft: 'auto' }}>
            <Icons.Search size={16} style={{ color: 'var(--fg-3)' }}/>
            <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search by name or email…"/>
          </div>
        </div>

        <div className="panel-body flush">
          {loading ? <PageLoader variant="table" rows={5}/> : filtered.length === 0 ? (
            <div style={{ padding: 30 }}>
              <EmptyState title="No matches" message="Try a different name or email."/>
            </div>
          ) : (
            <div className="scroll-table fade-in">
              <table className="tbl">
                <thead>
                  <tr>
                    <th {...sortable('name')}>Name{sortArrow('name')}</th>
                    <th {...sortable('email')}>Email{sortArrow('email')}</th>
                    <th>Role</th>
                    <th {...sortable('joined', { whiteSpace: 'nowrap' })}
                        title="Click to sort — newest first, click again for oldest first">
                      Joined{sortArrow('joined')}
                    </th>
                    <th className="r" {...sortable('uploads')}>Uploads{sortArrow('uploads')}</th>
                    <th></th>
                  </tr>
                </thead>
                <tbody>
                  {filtered.map(u => {
                    const ups = uploadCount[u.id] || 0;
                    return (
                      <tr key={u.id} style={{ cursor: 'pointer' }}
                          title="Open this student"
                          onClick={() => setOpenUser(u.id)}>
                        <td data-l="Name">
                          <div className="uploader-cell">
                            <span className="avatar-sm">{u.name.charAt(0)}</span>
                            <div className="meta">
                              <span className="nm">{u.name}</span>
                            </div>
                          </div>
                        </td>
                        <td data-l="Email"><span style={{ color: 'var(--fg-2)' }}>{u.email}</span></td>
                        <td data-l="Role">
                          <span className={`tag ${u.role === 'admin' ? 'tag-bark' : 'tag-soft'}`}>
                            {u.role === 'admin' ? 'Admin' : 'Student'}
                          </span>
                        </td>
                        <td data-l="Joined" style={{ whiteSpace: 'nowrap' }}>{fmtDate(u.joinedAt || u.created_at)}</td>
                        <td className="r" data-l="Uploads">
                          <span style={{ font: 'var(--type-body-bold)' }}>{ups}</span>
                        </td>
                        <td>
                          {u.role !== 'admin' && (
                            <button className="btn-icon" title="Send email"
                                    onClick={(e) => { e.stopPropagation(); setEmailTarget(u); }}>
                              <Icons.Mail size={15}/>
                            </button>
                          )}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </div>
      </section>

      <UserDetailModal userId={openUser} onClose={() => setOpenUser(null)}
                       onEmail={(u) => { setOpenUser(null); setEmailTarget(u); }}/>
      <SendEmailModal user={emailTarget} onClose={() => setEmailTarget(null)}/>
      {showBroadcast && (
        <BroadcastEmailModal studentCount={studentCount} onClose={() => setShowBroadcast(false)}/>
      )}
    </div>
  );
}

/* ============================================================
   Access Manager — admin grants / revokes access after BenefitPay payment
   ============================================================ */
function OrdersManager() {
  const { toast } = useToast();
  const [orders, setOrders]   = useStateAd([]);
  const [filter, setFilter]   = useStateAd('pending');
  const [loading, setLoading] = useStateAd(true);
  const [busyId, setBusyId]   = useStateAd(null);
  const [q, setQ]             = useStateAd('');

  function load() {
    setLoading(true);
    NotatiAPI.getAdminOrders(filter === 'all' ? '' : filter)
      .then(o => { setOrders(o); setLoading(false); })
      .catch(e => { toast.error('Could not load orders', e.message); setLoading(false); });
  }
  useEffectAd(load, [filter]);

  async function setStatus(order, newStatus) {
    setBusyId(order.id);
    try {
      const updated = await NotatiAPI.updateOrder(order.id, { status: newStatus });
      if (newStatus === 'paid') {
        toast.success('Order marked paid', `Unlocked ${order.item_count} item${order.item_count !== 1 ? 's' : ''} for ${order.user_name}.`);
      } else if (newStatus === 'cancelled') {
        toast.info('Order cancelled', '');
      }
      // Update the card in place so the result is visible (instead of the order
      // vanishing out of the current filter).
      setOrders(prev => prev.map(o => o.id === order.id ? { ...o, ...updated } : o));
    } catch (e) {
      toast.error('Update failed', e.message);
    } finally {
      setBusyId(null);
    }
  }

  const FILTERS = [
    { id: 'pending',   label: 'Pending' },
    { id: 'paid',      label: 'Paid' },
    { id: 'cancelled', label: 'Cancelled' },
    { id: 'all',       label: 'All' },
  ];

  const needle = q.trim().toLowerCase();
  const shown = needle
    ? orders.filter(o =>
        String(o.id).includes(needle)
        || (o.code || '').toLowerCase().includes(needle)
        || (o.user_email || '').toLowerCase().includes(needle)
        || (o.user_name || '').toLowerCase().includes(needle))
    : orders;

  return (
    <div>
      <div className="page-head">
        <div className="ttl">
          <h1>Orders</h1>
          <p className="sub">
            Students place orders from their bag and pay via BenefitPay. Once you receive payment,
            mark the order paid and that unlocks every note in it for the student automatically.
          </p>
        </div>
      </div>

      <div style={{ display: 'flex', gap: 12, marginBottom: 16, flexWrap: 'wrap', alignItems: 'center' }}>
        <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
          {FILTERS.map(f => (
            <button key={f.id}
                    className={`btn btn-sm ${filter === f.id ? 'btn-primary' : 'btn-soft'}`}
                    onClick={() => setFilter(f.id)}>
              {f.label}
            </button>
          ))}
        </div>
        <div className="search-mini" style={{ marginLeft: 'auto', minWidth: 240 }}>
          <Icons.Search size={16} style={{ color: 'var(--fg-3)' }}/>
          <input value={q} onChange={e => setQ(e.target.value)}
                 placeholder="Search by order code, ID, or email…"/>
        </div>
      </div>

      {loading ? (
        <PageLoader/>
      ) : shown.length === 0 ? (
        <EmptyState title="No orders here"
                    message={q.trim()
                      ? 'No orders match your search.'
                      : 'Orders placed by students will appear in this list.'}/>
      ) : (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
          {shown.map(o => (
            <section key={o.id} className="panel">
              <div className="panel-body">
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start',
                              gap: 12, flexWrap: 'wrap' }}>
                  <div style={{ minWidth: 0 }}>
                    <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
                      <span style={{ font: 'var(--type-h3)', color: 'var(--fg-1)', fontWeight: 700 }}>
                        Order #{o.id} · {o.user_name}
                      </span>
                      {o.code && (
                        <span style={{ background: 'rgba(122, 155, 107, .14)', color: 'var(--notati-forest)',
                                       font: 'var(--type-label)', fontSize: 12, fontWeight: 800,
                                       letterSpacing: '.08em', padding: '3px 10px',
                                       borderRadius: 'var(--r-pill)', border: '1px solid var(--notati-sage)' }}>
                          {o.code}
                        </span>
                      )}
                    </div>
                    <div style={{ font: 'var(--type-caption)', fontStyle: 'normal', fontSize: 12, color: 'var(--fg-3)', marginTop: 2 }}>
                      {o.user_email} · {fmtDate(o.created_at)}
                    </div>
                  </div>
                  <div style={{ textAlign: 'right', flexShrink: 0 }}>
                    <span style={{ ...ORDER_STATUS_STYLE[o.status], font: 'var(--type-label)', fontSize: 10,
                                   padding: '3px 10px', borderRadius: 'var(--r-pill)', textTransform: 'uppercase' }}>
                      {o.status}
                    </span>
                    <div style={{ fontSize: 18, fontWeight: 800, color: 'var(--notati-walnut)', marginTop: 6 }}>
                      BD {Number(o.total).toFixed(3)}
                    </div>
                  </div>
                </div>

                <div style={{ marginTop: 12, display: 'flex', flexDirection: 'column', gap: 6,
                              borderTop: '1px solid var(--border-2)', paddingTop: 12 }}>
                  {(o.items || []).map(it => (
                    <div key={it.id} style={{ display: 'flex', justifyContent: 'space-between', gap: 12, fontSize: 13 }}>
                      <span style={{ color: 'var(--fg-2)', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                        {it.course_name} Ch.{it.chapter_number}: {it.chapter_title}
                      </span>
                      <span style={{ color: 'var(--fg-3)', whiteSpace: 'nowrap' }}>BD {Number(it.price).toFixed(3)}</span>
                    </div>
                  ))}
                  {o.discount_code && (
                    <div style={{ display: 'flex', justifyContent: 'space-between', gap: 12, fontSize: 13,
                                  marginTop: 4, paddingTop: 8, borderTop: '1px dashed var(--border-2)',
                                  color: 'var(--notati-forest)', fontWeight: 600 }}>
                      <span>Discount code <strong>{o.discount_code}</strong> ({o.discount_percent}% off)
                        {o.subtotal != null && <span style={{ color: 'var(--fg-3)', fontWeight: 400 }}> · subtotal BD {Number(o.subtotal).toFixed(3)}</span>}
                      </span>
                      <span style={{ whiteSpace: 'nowrap' }}>−BD {(Number(o.subtotal) - Number(o.total)).toFixed(3)}</span>
                    </div>
                  )}
                </div>

                {o.status === 'pending' && (
                  <div style={{ display: 'flex', gap: 8, marginTop: 14, flexWrap: 'wrap' }}>
                    <button className="btn btn-primary btn-sm" disabled={busyId === o.id}
                            onClick={() => setStatus(o, 'paid')}>
                      <Icons.Check size={14}/> Mark paid &amp; unlock
                    </button>
                    <button className="btn btn-ghost btn-sm" disabled={busyId === o.id}
                            onClick={() => setStatus(o, 'cancelled')}
                            style={{ color: 'var(--notati-crimson)' }}>
                      Cancel order
                    </button>
                  </div>
                )}
                {o.status === 'paid' && o.paid_at && (
                  <div style={{ marginTop: 12, fontSize: 12, color: 'var(--notati-forest)',
                                display: 'inline-flex', alignItems: 'center', gap: 5 }}>
                    <Icons.Check size={13}/> Paid {fmtDate(o.paid_at)}
                  </div>
                )}
                {o.status === 'cancelled' && (
                  <div style={{ display: 'flex', gap: 8, marginTop: 14 }}>
                    <button className="btn btn-soft btn-sm" disabled={busyId === o.id}
                            onClick={() => setStatus(o, 'paid')}>
                      <Icons.Check size={14}/> Mark paid &amp; unlock
                    </button>
                  </div>
                )}
              </div>
            </section>
          ))}
        </div>
      )}
    </div>
  );
}

function AccessManager() {
  const { toast } = useToast();
  const [email, setEmail]               = useStateAd('');
  const [foundUser, setFoundUser]       = useStateAd(null);
  const [notFound, setNotFound]         = useStateAd(false);
  const [accessMap, setAccessMap]       = useStateAd({}); // { noteNumId: accessId }
  const [noteQ, setNoteQ]               = useStateAd('');
  const [accessFilter, setAccessFilter] = useStateAd('all');
  const [notes, setNotes]               = useStateAd([]);
  const [users, setUsers]               = useStateAd([]);
  const [loadingNotes, setLoadingNotes] = useStateAd(true);

  useEffectAd(() => {
    Promise.all([NotatiAPI.getNotes(), NotatiAPI.getUsers()])
      .then(([n, u]) => { setNotes(n); setUsers(u); setLoadingNotes(false); })
      .catch(() => setLoadingNotes(false));
  }, []);

  async function searchUser(e) {
    e && e.preventDefault();
    const emailLower = email.trim().toLowerCase();
    const u = users.find(x => x.email.toLowerCase() === emailLower && x.role !== 'admin');
    if (u) {
      setFoundUser(u);
      setNotFound(false);
      setNoteQ('');
      setAccessFilter('all');
      try {
        const access = await NotatiAPI.getAccessList(u.id);
        const map = {};
        access.forEach(a => { map[String(a.note)] = a.id; });
        setAccessMap(map);
      } catch(e2) {
        toast.error('Could not load access', e2.message);
      }
    } else {
      setFoundUser(null);
      setNotFound(true);
      setAccessMap({});
    }
  }

  async function grant(note) {
    if (!foundUser) return;
    try {
      const a = await NotatiAPI.grantAccess(foundUser.id, note._numId);
      setAccessMap(prev => ({ ...prev, [String(note._numId)]: a.id }));
      toast.success('Access granted', `${foundUser.name} can now read Ch.${note.chapterNumber}.`);
    } catch(e2) {
      toast.error('Could not grant', e2.message);
    }
  }

  async function revoke(note) {
    if (!foundUser) return;
    const accessId = accessMap[String(note._numId)];
    if (!accessId) return;
    try {
      await NotatiAPI.revokeAccess(accessId);
      setAccessMap(prev => { const m = { ...prev }; delete m[String(note._numId)]; return m; });
      toast.info('Access removed', `${foundUser.name} no longer has access to Ch.${note.chapterNumber}.`);
    } catch(e2) {
      toast.error('Could not revoke', e2.message);
    }
  }

  const groupedNotes = useMemoAd(() => {
    const ql = noteQ.trim().toLowerCase();
    const filtered = notes.filter(n => {
      const isFree = !n.price || Number(n.price) === 0;
      const owned  = !!accessMap[String(n._numId)];
      if (accessFilter === 'granted' && !(owned || isFree)) return false;
      if (accessFilter === 'locked'  && (owned || isFree))  return false;
      if (!ql) return true;
      return [n.title, n.courseName, n.chapterTitle, n.college, String(n.chapterNumber)].some(
        s => (s || '').toLowerCase().includes(ql)
      );
    });
    const map = {};
    filtered.forEach(n => {
      if (!map[n.courseName]) map[n.courseName] = { courseName: n.courseName, college: n.college, notes: [] };
      map[n.courseName].notes.push(n);
    });
    Object.values(map).forEach(g => g.notes.sort((a, b) => Number(a.chapterNumber) - Number(b.chapterNumber)));
    return Object.values(map).sort((a, b) => a.courseName.localeCompare(b.courseName));
  }, [notes, noteQ, accessFilter, accessMap]);

  const paidNotes   = notes.filter(n => n.price && Number(n.price) > 0);
  const grantedPaid = paidNotes.filter(n => !!accessMap[String(n._numId)]).length;

  return (
    <div>
      <div className="page-head">
        <div className="ttl">
          <h1>Unlock access</h1>
          <p className="sub">
            After receiving a BenefitPay payment, find the student by email then grant them access to the chapter they paid for.
            Each unlock of a paid chapter is a sale: it is filed under the current semester at today's price, in Insights and in the sales record.
          </p>
        </div>
      </div>

      {/* Step 1 — find student */}
      <section className="panel">
        <div className="panel-head"><h3>1 · Find student</h3></div>
        <div className="panel-body">
          <form onSubmit={searchUser} style={{ display: 'flex', gap: 10, alignItems: 'flex-end', maxWidth: 540 }}>
            <div className="field" style={{ flex: 1, margin: 0 }}>
              <label>Student email</label>
              <input value={email} onChange={(e) => setEmail(e.target.value)}
                     placeholder="e.g. mariam@gmail.com" type="email" required/>
            </div>
            <button type="submit" className="btn btn-primary" style={{ flexShrink: 0 }}>
              <Icons.Search size={15}/> Find
            </button>
          </form>
          {notFound && (
            <div className="err" style={{ marginTop: 14 }}>No student found with that email address.</div>
          )}
        </div>
      </section>

      {/* Step 2 — manage access */}
      {foundUser && (
        <section className="panel" style={{ marginTop: 16 }}>
          <div className="panel-head">
            <h3>2 · Manage access</h3>
          </div>
          <div className="panel-body">

            {/* Student card */}
            <div style={{ display: 'flex', alignItems: 'center', gap: 14,
                          padding: '14px 18px', background: 'var(--bg-section)',
                          border: '1px solid var(--border-2)', borderRadius: 'var(--r-5)',
                          marginBottom: 20 }}>
              <span className="avatar-sm" style={{ width: 40, height: 40, fontSize: 18 }}>
                {foundUser.name.charAt(0)}
              </span>
              <div style={{ flex: 1 }}>
                <div style={{ font: 'var(--type-h3)', color: 'var(--fg-1)', marginBottom: 2 }}>{foundUser.name}</div>
                <div style={{ font: 'var(--type-caption)', fontStyle: 'normal', fontSize: 12, color: 'var(--fg-3)' }}>
                  {foundUser.email} · Joined {fmtDate(foundUser.joinedAt)}
                </div>
              </div>
              <div style={{ textAlign: 'right' }}>
                <div style={{ font: 'var(--type-h3)', color: 'var(--notati-walnut)', fontSize: 22, fontWeight: 800 }}>
                  {grantedPaid}
                </div>
                <div style={{ font: 'var(--type-caption)', fontStyle: 'normal', fontSize: 11, color: 'var(--fg-3)' }}>
                  paid chapters unlocked
                </div>
              </div>
            </div>

            {/* Search + filter bar */}
            <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap', marginBottom: 16, alignItems: 'center' }}>
              <div className="search-mini" style={{ flex: 1, minWidth: 220 }}>
                <Icons.Search size={16} style={{ color: 'var(--fg-3)' }}/>
                <input value={noteQ} onChange={(e) => setNoteQ(e.target.value)}
                       placeholder="Search by course, chapter, or title…"/>
              </div>
              <div className="filters" style={{ margin: 0 }}>
                {[
                  { id: 'all',     label: 'All notes' },
                  { id: 'granted', label: 'Has access' },
                  { id: 'locked',  label: 'Locked' }
                ].map(o => (
                  <button key={o.id}
                          className={`btn btn-sm ${accessFilter === o.id ? 'btn-primary' : 'btn-soft'}`}
                          onClick={() => setAccessFilter(o.id)}>
                    {o.label}
                  </button>
                ))}
              </div>
            </div>

            {/* Notes grouped by course */}
            {loadingNotes ? <PageLoader rows={4}/> : notes.length === 0 ? (
              <EmptyState title="No published notes" message="Publish some notes first."/>
            ) : groupedNotes.length === 0 ? (
              <EmptyState title="No matches" message="Try a different search term or filter."/>
            ) : (
              <div style={{ display: 'flex', flexDirection: 'column', gap: 20 }}>
                {groupedNotes.map(({ courseName, college, notes: cNotes }) => (
                  <div key={courseName}>
                    {/* Course header */}
                    <div style={{ display: 'flex', alignItems: 'center', gap: 10, marginBottom: 8 }}>
                      <span className="tag tag-walnut" style={{ fontSize: 12 }}>{courseName}</span>
                      <span style={{ font: 'var(--type-caption)', fontStyle: 'normal', fontSize: 12, color: 'var(--fg-3)' }}>
                        {college}
                      </span>
                      <div style={{ flex: 1, height: 1, background: 'var(--border-2)' }}/>
                      <span style={{ font: 'var(--type-caption)', fontStyle: 'normal', fontSize: 12, color: 'var(--fg-3)' }}>
                        {cNotes.length} chapter{cNotes.length !== 1 ? 's' : ''}
                      </span>
                    </div>

                    {/* Chapter rows */}
                    <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
                      {cNotes.map(n => {
                        const owned   = !!accessMap[String(n._numId)];
                        const isFree  = !n.price || Number(n.price) === 0;
                        return (
                          <div key={n.id} style={{
                            display: 'flex', alignItems: 'center', gap: 12,
                            padding: '10px 14px', borderRadius: 'var(--r-5)',
                            border: '1px solid var(--border-1)',
                            background: isFree ? 'var(--bg-card)' : owned ? 'var(--bg-card)' : 'var(--bg-card)'
                          }}>
                            {/* Chapter bubble */}
                            <div style={{ width: 36, height: 36, borderRadius: 'var(--r-3)', flexShrink: 0,
                                          background: isFree ? 'var(--notati-sage)' : owned ? 'var(--notati-walnut)' : 'var(--bg-card-2)',
                                          display: 'flex', alignItems: 'center', justifyContent: 'center',
                                          color: (isFree || owned) ? 'var(--notati-paper)' : 'var(--fg-3)',
                                          fontSize: 14, fontWeight: 700 }}>
                              {n.chapterNumber}
                            </div>

                            {/* Chapter info */}
                            <div style={{ flex: 1, minWidth: 0 }}>
                              <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                                <span style={{ font: 'var(--type-body)', fontWeight: 600, color: 'var(--fg-1)', fontSize: 14 }}>
                                  Ch.{n.chapterNumber}: {n.chapterTitle}
                                </span>
                                {isFree ? (
                                  <span className="tag tag-soft" style={{ fontSize: 10 }}>FREE</span>
                                ) : (
                                  <span className="tag tag-bark" style={{ fontSize: 10 }}>BD {Number(n.price).toFixed(3)}</span>
                                )}
                              </div>
                              <div style={{ font: 'var(--type-caption)', fontStyle: 'normal', fontSize: 12,
                                            color: 'var(--fg-3)', marginTop: 2, whiteSpace: 'nowrap',
                                            overflow: 'hidden', textOverflow: 'ellipsis' }}>
                                {n.title}
                              </div>
                            </div>

                            {/* Action */}
                            <div style={{ flexShrink: 0, display: 'flex', alignItems: 'center', gap: 8 }}>
                              {isFree ? (
                                <span style={{ font: 'var(--type-label)', fontSize: 11, color: 'var(--fg-3)' }}>
                                  Free for everyone
                                </span>
                              ) : owned ? (
                                <>
                                  <span style={{ display: 'inline-flex', alignItems: 'center', gap: 5,
                                                 color: 'var(--notati-sage)', font: 'var(--type-label)', fontSize: 12 }}>
                                    <Icons.Check size={14}/> Has access
                                  </span>
                                  <button className="btn btn-danger btn-sm" onClick={() => revoke(n)}>
                                    <Icons.Close size={12}/> Revoke
                                  </button>
                                </>
                              ) : (
                                <button className="btn btn-primary btn-sm" onClick={() => grant(n)}>
                                  <Icons.Lock size={12}/> Grant access
                                </button>
                              )}
                            </div>
                          </div>
                        );
                      })}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        </section>
      )}
    </div>
  );
}

/* ============================================================
   Testimonials Manager (admin)
   ============================================================ */
function TestimonialsManager() {
  const { toast } = useToast();
  const [items,   setItems]   = useStateAd([]);
  const [loading, setLoading] = useStateAd(true);

  function load() {
    setLoading(true);
    NotatiAPI.getAdminTestimonials()
      .then(data => { setItems(data); setLoading(false); })
      .catch(() => setLoading(false));
  }

  useEffectAd(load, []);

  const [editing, setEditing] = useStateAd(null);   // { id, text }

  function replace(updated) {
    setItems(prev => prev.map(x => x.id === updated.id ? { ...x, ...updated } : x));
  }

  async function patch(item, body, said) {
    try {
      replace(await NotatiAPI.updateTestimonial(item.id, body));
      if (said) toast.success(said, item.user_name);
    } catch(e) { toast.error('Failed', e.message || 'Could not save.'); }
  }

  const approve    = item => patch(item, { approved: true },  'Approved');
  const unapprove  = item => patch(item, { approved: false }, 'Taken down');
  const toggleStar = item => patch(item, { featured: !item.featured },
                                   item.featured ? 'Unfeatured' : 'Featured');

  async function saveText() {
    const item = items.find(x => x.id === editing.id);
    const text = editing.text.trim();
    if (text.length < 10) { toast.error('Too short', 'At least 10 characters.'); return; }
    await patch(item, { text }, 'Review edited');
    setEditing(null);
  }

  async function reject(item) {
    try {
      await NotatiAPI.deleteTestimonial(item.id);
      toast.success('Removed', item.user_name);
      load();
    } catch(e) { toast.error('Failed', 'Could not remove.'); }
  }

  const pending  = items.filter(i => !i.approved);
  // Featured first, matching the order the public actually sees them in.
  const approved = items.filter(i => i.approved)
                        .sort((a, b) => (b.featured ? 1 : 0) - (a.featured ? 1 : 0));

  function row(item) {
    const isEditing = editing && editing.id === item.id;
    return (
      <div key={item.id} className="testimonial-row">
        <div className="tr-body">
          {isEditing ? (
            <textarea value={editing.text} rows={3} maxLength={300} autoFocus
                      onChange={e => setEditing({ ...editing, text: e.target.value })}
                      style={{ width: '100%', padding: '8px 10px', borderRadius: 'var(--r-4)',
                               border: '1px solid var(--border-1)', background: 'var(--bg-section)',
                               color: 'var(--fg-1)', font: 'inherit', fontSize: 14,
                               resize: 'vertical' }}/>
          ) : (
            <div className="tr-text">
              {item.rating ? (
                <span style={{ color: 'var(--notati-amber)', marginRight: 6 }}>
                  {'★'.repeat(item.rating)}
                </span>
              ) : null}
              "{item.text}"
            </div>
          )}
          <div className="tr-meta">
            {item.user_name}{item.course ? ` · ${item.course}` : ''}{item.user_college ? ` · ${item.user_college}` : ''}
            {/* The student chose how to be credited; say so, and show the real
                name, so the admin always knows who actually wrote it. */}
            {item.name_style && item.name_style !== 'full' && (
              <span style={{ color: 'var(--fg-3)', marginLeft: 8 }}>
                (really {item.real_name} — shown as {item.name_style === 'anonymous' ? 'anonymous' : 'first name'})
              </span>
            )}
            {item.verified && (
              <span style={{ marginLeft: 8, color: 'var(--notati-forest)', fontWeight: 600 }}>
                ✓ Verified buyer
              </span>
            )}
            {item.featured && (
              <span style={{ marginLeft: 8, color: 'var(--notati-amber)', fontWeight: 600 }}>
                ★ Featured
              </span>
            )}
            <span style={{ color: 'var(--fg-3)', marginLeft: 8 }}>{item.user_email}</span>
          </div>
        </div>
        <div className="tr-acts">
          {isEditing ? (
            <>
              <button className="btn btn-primary btn-sm" onClick={saveText}>
                <Icons.Check size={13}/> Save
              </button>
              <button className="btn btn-ghost btn-sm" onClick={() => setEditing(null)}>
                Cancel
              </button>
            </>
          ) : (
            <>
              {!item.approved ? (
                <button className="btn btn-primary btn-sm" onClick={() => approve(item)}>
                  <Icons.Check size={13}/> Approve
                </button>
              ) : (
                <>
                  <button className="btn btn-soft btn-sm" onClick={() => toggleStar(item)}
                          title="Pin it to the front of the landing page and course pages">
                    {item.featured ? '★ Unfeature' : '☆ Feature'}
                  </button>
                  <button className="btn btn-soft btn-sm" onClick={() => unapprove(item)}
                          title="Take it off the site without deleting it">
                    Take down
                  </button>
                </>
              )}
              <button className="btn btn-soft btn-sm"
                      onClick={() => setEditing({ id: item.id, text: item.text })}>
                <Icons.Edit size={13}/> Edit
              </button>
              <button className="btn btn-danger btn-sm" onClick={() => reject(item)}>
                <Icons.Trash size={13}/> Delete
              </button>
            </>
          )}
        </div>
      </div>
    );
  }

  return (
    <div>
      <div className="page-head">
        <div className="ttl">
          <h1>Testimonials</h1>
          <p className="sub">
            Approve a review to show it on the landing page, on its course, and on the
            login screen. Feature the best ones to pin them to the front. Nothing is
            public until you approve it.
          </p>
        </div>
      </div>

      <section className="panel" style={{ marginBottom: 24 }}>
        <div className="panel-head">
          <h3>Pending approval <span className="badge badge-amber">{pending.length}</span></h3>
        </div>
        <div className="panel-body">
          {loading ? <PageLoader rows={3}/> : pending.length === 0 ? (
            <EmptyState title="All clear" message="No testimonials waiting for review."/>
          ) : pending.map(item => row(item))}
        </div>
      </section>

      <section className="panel">
        <div className="panel-head">
          <h3>Live on site <span className="badge badge-sage">{approved.length}</span></h3>
        </div>
        <div className="panel-body">
          {loading ? <PageLoader rows={3}/> : approved.length === 0 ? (
            <EmptyState title="None approved yet" message="Approve some reviews above."/>
          ) : approved.map(item => row(item))}
        </div>
      </section>
    </div>
  );
}

/* ============================================================
   Sales View — revenue breakdown by college / course / chapter
   ============================================================ */
// How many courses Insights draws at once. The rest wait behind 'Load more',
// so opening a tab draws a screenful rather than every course and chapter.
const INSIGHTS_PAGE = 15;

/* The 'Load more' row under a long Insights list. */
function LoadMoreRow({ colSpan, remaining, onMore, indent }) {
  if (remaining <= 0) return null;
  return (
    <tr>
      <td colSpan={colSpan} style={{ textAlign: 'center', padding: '10px 12px' }}>
        <button className="btn btn-soft btn-sm" style={{ marginLeft: indent || 0 }}
                onClick={e => { e.stopPropagation(); onMore(); }}>
          Load more <span style={{ opacity: .7 }}>({remaining} more)</span>
        </button>
      </td>
    </tr>
  );
}

function SalesView({ salesData, loading, semesterLabel }) {
  const [collegeFilter,    setCollegeFilter]    = useStateAd('all');
  const [sortBy,           setSortBy]           = useStateAd('revenue');
  const [expandedColleges, setExpandedColleges] = useStateAd(() => new Set());
  const [expandedCourses,  setExpandedCourses]  = useStateAd(() => new Set());
  // Courses drawn per opened college, before 'Load more'.
  const [courseLimit,      setCourseLimit]      = useStateAd({});

  // The hand-kept record for the semesters before the website (null for the
  // website's own terms). Its course rows sit in the same tree as the live
  // ones; a single old term has copies per course but only one revenue figure
  // for the whole term, so that goes on the card rather than the rows.
  const record = (salesData && salesData.history) || null;
  const recordRows = useMemoAd(() => (record ? record.rows : []), [record]);

  const colleges = useMemoAd(() => {
    if (!salesData) return [];
    return Array.from(new Set([...salesData.rows, ...recordRows].map(r => r.college))).sort();
  }, [salesData, recordRows]);

  const { filteredRows, filteredRecord, filteredRevenue, filteredSales, filteredDiscounted, filteredSaved,
          recordRevenue, recordCopies } = useMemoAd(() => {
    if (!salesData) return { filteredRows: [], filteredRecord: [], filteredRevenue: 0, filteredSales: 0,
                             filteredDiscounted: 0, filteredSaved: 0, recordRevenue: 0, recordCopies: 0 };
    const inScope = r => collegeFilter === 'all' || r.college === collegeFilter;
    const rows = salesData.rows.filter(inScope);
    const old  = recordRows.filter(inScope);
    const revenue = rows.reduce((s, r) => s + Number(r.revenue), 0);
    const gross   = rows.reduce((s, r) => s + Number(r.gross_revenue != null ? r.gross_revenue : r.revenue), 0);
    // A term's revenue that was never split by course can only be shown when
    // nothing is filtered out — a college filter would have to guess its share.
    const oldRevenue = !record ? 0
      : collegeFilter === 'all' ? Number(record.revenue)
      : old.reduce((s, r) => s + Number(r.revenue || 0), 0);
    const oldCopies = old.reduce((s, r) => s + r.sales, 0);
    return {
      filteredRows: rows,
      filteredRecord: old,
      filteredRevenue: revenue + oldRevenue,
      filteredSales:   rows.reduce((s, r) => s + r.sales, 0) + oldCopies,
      filteredDiscounted: rows.reduce((s, r) => s + (r.discounted_sales || 0), 0),
      filteredSaved: gross - revenue,
      recordRevenue: oldRevenue,
      recordCopies: oldCopies,
    };
  }, [salesData, recordRows, record, collegeFilter]);

  const grouped = useMemoAd(() => {
    const map = {};
    const node = (college, cn) => {
      if (!map[college]) map[college] = { revenue: 0, sales: 0, discounted: 0, courses: {} };
      if (!map[college].courses[cn]) map[college].courses[cn] = { revenue: 0, sales: 0, discounted: 0, chapters: [], record: null };
      return map[college].courses[cn];
    };
    filteredRows.forEach(r => {
      const co = node(r.college, r.course_name);
      map[r.college].revenue    += Number(r.revenue);
      map[r.college].sales      += r.sales;
      map[r.college].discounted += (r.discounted_sales || 0);
      co.revenue    += Number(r.revenue);
      co.sales      += r.sales;
      co.discounted += (r.discounted_sales || 0);
      co.chapters.push(r);
    });
    filteredRecord.forEach(r => {
      const co = node(r.college, r.course_name);
      map[r.college].revenue += Number(r.revenue || 0);
      map[r.college].sales   += r.sales;
      co.revenue += Number(r.revenue || 0);
      co.sales   += r.sales;
      co.record   = r;
    });
    const entries = Object.entries(map);
    entries.sort((a, b) => sortBy === 'revenue' ? b[1].revenue - a[1].revenue : b[1].sales - a[1].sales);
    return entries;
  }, [filteredRows, filteredRecord, sortBy]);

  function toggleCollege(college) {
    setExpandedColleges(prev => {
      const next = new Set(prev);
      if (next.has(college)) next.delete(college); else next.add(college);
      return next;
    });
  }
  function toggleCourse(key) {
    setExpandedCourses(prev => {
      const next = new Set(prev);
      if (next.has(key)) next.delete(key); else next.add(key);
      return next;
    });
  }

  if (loading) return <PageLoader rows={5}/>;
  if (!salesData || (salesData.rows.length === 0 && !record)) return (
    <EmptyState title={semesterLabel ? `No sales in ${semesterLabel} yet` : 'No sales yet'}
                message={semesterLabel
                  ? 'Nothing has sold in this semester so far. Pick another semester, or "All semesters" for everything.'
                  : 'Sales appear here once students start buying paid chapters.'}/>
  );

  // Copies that were never written down (the summers) read as a dash, not a zero.
  const copiesUnknown = record && record.copies == null && filteredSales === 0;
  const fmt = n => Number(n).toLocaleString('en-GB', { minimumFractionDigits: 3, maximumFractionDigits: 3 });

  return (
    <div>
      {/* Summary cards */}
      <div style={{ display: 'flex', gap: 16, marginBottom: 24, flexWrap: 'wrap' }}>
        {[
          { label: 'Total revenue', value: `BD ${fmt(filteredRevenue)}`,
            sub: record ? (recordRevenue > 0 ? `incl. BD ${fmt(recordRevenue)} from your record` : 'website only — record revenue not split by college')
                        : 'after discounts',
            color: 'var(--notati-walnut)' },
          { label: 'Total sales',   value: copiesUnknown ? '—' : filteredSales.toLocaleString('en-GB'),
            sub: copiesUnknown ? 'copies were not written down' : record ? `incl. ${recordCopies.toLocaleString('en-GB')} from your record` : 'access grants sold',
            color: 'var(--notati-amber)' },
          { label: 'Sold with discount', value: String(filteredDiscounted),
            sub: filteredSaved > 0 ? `BD ${filteredSaved.toFixed(3)} given off` : 'no discounts used',
            color: 'var(--notati-forest)' },
          { label: 'Avg per sale',  value: `BD ${filteredSales > 0 ? fmt(filteredRevenue / filteredSales) : '0.000'}`,
            sub: 'average paid', color: 'var(--fg-1)' },
        ].map(card => (
          <div key={card.label} style={{ flex: 1, minWidth: 160, background: 'var(--bg-section)',
                        border: '1px solid var(--border-1)', borderRadius: 'var(--r-5)', padding: '16px 20px' }}>
            <div style={{ fontSize: 11, color: 'var(--fg-3)', fontWeight: 600,
                          textTransform: 'uppercase', letterSpacing: '.06em', marginBottom: 6 }}>
              {card.label}
            </div>
            <div style={{ fontSize: 26, fontWeight: 800, color: card.color, lineHeight: 1 }}>
              {card.value}
            </div>
            <div style={{ fontSize: 12, color: 'var(--fg-3)', marginTop: 6 }}>{card.sub}</div>
          </div>
        ))}
      </div>

      {record && (
        <p style={{ fontSize: 13, color: 'var(--fg-3)', margin: '-8px 0 20px', lineHeight: 1.5 }}>
          <strong style={{ color: 'var(--fg-2)' }}>From your hand-kept record</strong>
          {record.semester ? ` (${record.semester})` : ' (before the website)'}:{' '}
          {record.copies == null ? 'revenue only — copies were not written down for the summers'
            : `${record.copies.toLocaleString('en-GB')} copies, BD ${fmt(record.revenue)}`}.
          {record.revenue_by_course
            ? (Number(record.unallocated) > 0
                ? ` BD ${fmt(record.unallocated)} of that is not split by course — the summer semesters were only ever tracked month by month.`
                : '')
            : ' Revenue per course was not recorded back then, so the course rows show copies only.'}
        </p>
      )}

      {/* Filter + sort bar */}
      <div style={{ display: 'flex', gap: 12, flexWrap: 'wrap', alignItems: 'center', marginBottom: 16 }}>
        <select className="filter-select" value={collegeFilter}
                onChange={e => setCollegeFilter(e.target.value)}>
          <option value="all">All colleges</option>
          {colleges.map(c => <option key={c} value={c}>{c}</option>)}
        </select>
        <select className="filter-select" value={sortBy}
                onChange={e => setSortBy(e.target.value)}>
          <option value="revenue">Sort by revenue</option>
          <option value="sales">Sort by sales</option>
        </select>
        <div style={{ marginLeft: 'auto', display: 'flex', gap: 8 }}>
          <button className="btn btn-soft btn-sm"
                  onClick={() => setExpandedColleges(new Set(grouped.map(([c]) => c)))}>
            Expand all
          </button>
          <button className="btn btn-soft btn-sm"
                  onClick={() => { setExpandedColleges(new Set()); setExpandedCourses(new Set()); }}>
            Collapse all
          </button>
        </div>
      </div>

      {/* Tree table */}
      {grouped.length === 0 ? (
        <EmptyState title={record && record.copies == null ? 'Only the revenue was recorded' : 'No matches'}
                    message={record && record.copies == null
                      ? 'The record has this semester\'s revenue but not which courses it came from.'
                      : 'Try a different college filter.'}/>
      ) : (
        <section className="panel">
          <div className="panel-body flush">
            <div className="scroll-table">
              <table className="tbl">
                <thead>
                  <tr>
                    <th>Name</th>
                    <th className="r" style={{ width: 90 }}>Sales</th>
                    <th className="r" style={{ width: 130 }}>Revenue</th>
                  </tr>
                </thead>
                <tbody>
                  {grouped.map(([college, cData]) => {
                    const colExpanded = expandedColleges.has(college);
                    const courseEntries = Object.entries(cData.courses).sort((a, b) =>
                      sortBy === 'revenue' ? b[1].revenue - a[1].revenue : b[1].sales - a[1].sales
                    );
                    const rows = [
                      <tr key={`col-${college}`} onClick={() => toggleCollege(college)}
                          style={{ cursor: 'pointer', background: 'var(--bg-section)' }}>
                        <td data-l="Name">
                          <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
                            <span style={{ fontSize: 11, color: 'var(--fg-3)', width: 14,
                                           textAlign: 'center', flexShrink: 0, userSelect: 'none' }}>
                              {colExpanded ? '▾' : '▸'}
                            </span>
                            <span style={{ fontWeight: 700, fontSize: 14, color: 'var(--fg-1)' }}>
                              {college}
                            </span>
                            <span style={{ fontSize: 12, color: 'var(--fg-3)' }}>
                              · {courseEntries.length} course{courseEntries.length !== 1 ? 's' : ''}
                            </span>
                            {cData.discounted > 0 && (
                              <span className="tag" style={{ fontSize: 10,
                                    background: 'rgba(122,155,107,.16)', color: 'var(--notati-forest)' }}>
                                {cData.discounted} discounted
                              </span>
                            )}
                          </div>
                        </td>
                        <td className="r" data-l="Sales">
                          <span style={{ fontWeight: 700, fontSize: 14 }}>{cData.sales}</span>
                        </td>
                        <td className="r" data-l="Revenue">
                          <span style={{ fontWeight: 700, fontSize: 14, color: 'var(--notati-walnut)' }}>
                            BD {fmt(cData.revenue)}
                          </span>
                        </td>
                      </tr>
                    ];
                    const limit = courseLimit[college] || INSIGHTS_PAGE;
                    if (colExpanded) {
                      courseEntries.slice(0, limit).forEach(([course, coData]) => {
                        const courseKey = `${college}::${course}`;
                        const coExpanded = expandedCourses.has(courseKey);
                        const chapters = [...coData.chapters].sort((a, b) => a.chapter_number - b.chapter_number);
                        rows.push(
                          <tr key={`co-${courseKey}`} onClick={() => toggleCourse(courseKey)}
                              style={{ cursor: 'pointer' }}>
                            <td data-l="Name">
                              <div style={{ display: 'flex', alignItems: 'center', gap: 10, paddingLeft: 24 }}>
                                <span style={{ fontSize: 11, color: 'var(--fg-3)', width: 14,
                                               textAlign: 'center', flexShrink: 0, userSelect: 'none' }}>
                                  {coExpanded ? '▾' : '▸'}
                                </span>
                                <span className="tag tag-walnut" style={{ fontSize: 12 }}>{course}</span>
                                <span style={{ fontSize: 12, color: 'var(--fg-3)' }}>
                                  {chapters.length ? `${chapters.length} ch.` : 'from your record'}
                                </span>
                                {coData.discounted > 0 && (
                                  <span className="tag" style={{ fontSize: 10,
                                        background: 'rgba(122,155,107,.16)', color: 'var(--notati-forest)' }}>
                                    {coData.discounted} discounted
                                  </span>
                                )}
                              </div>
                            </td>
                            <td className="r" data-l="Sales">
                              <span style={{ fontSize: 13, color: 'var(--fg-2)' }}>{coData.sales}</span>
                            </td>
                            <td className="r" data-l="Revenue">
                              <span style={{ fontSize: 13, color: 'var(--fg-2)' }}>
                                {coData.record && !coData.record.revenue && !chapters.length ? '—' : `BD ${fmt(coData.revenue)}`}
                              </span>
                            </td>
                          </tr>
                        );
                        if (coExpanded && coData.record) {
                          // The copies this course sold before the website, as one line
                          // under the live chapters — so the course total adds up in view.
                          const rec = coData.record;
                          rows.push(
                            <tr key={`rec-${courseKey}`}>
                              <td data-l="Name">
                                <div style={{ display: 'flex', alignItems: 'center', gap: 10, paddingLeft: 64 }}>
                                  <div style={{
                                    width: 28, height: 28, borderRadius: 'var(--r-3)', flexShrink: 0,
                                    background: 'var(--bg-card-2)', color: 'var(--fg-3)',
                                    display: 'flex', alignItems: 'center', justifyContent: 'center',
                                    fontSize: 12, fontWeight: 700
                                  }}>
                                    <Icons.FileText size={13}/>
                                  </div>
                                  <div style={{ minWidth: 0 }}>
                                    <span style={{ fontSize: 13, color: 'var(--fg-1)', fontWeight: 600 }}>
                                      {record.semester ? `Before the website · ${record.semester}` : 'Before the website · Semesters 1–9'}
                                    </span>
                                    <span className="tag tag-soft" style={{ marginLeft: 8, fontSize: 10 }}>record</span>
                                  </div>
                                </div>
                              </td>
                              <td className="r" data-l="Sales">
                                <span style={{ fontSize: 13, color: 'var(--fg-2)' }}>{rec.sales}</span>
                              </td>
                              <td className="r" data-l="Revenue">
                                <span style={{ fontSize: 13, color: 'var(--fg-3)' }}>
                                  {rec.revenue ? `BD ${fmt(rec.revenue)}` : 'not recorded'}
                                </span>
                              </td>
                            </tr>
                          );
                        }
                        if (coExpanded) {
                          chapters.forEach(ch => {
                            rows.push(
                              <tr key={`ch-${ch.id}`}>
                                <td data-l="Name">
                                  <div style={{ display: 'flex', alignItems: 'center', gap: 10, paddingLeft: 64 }}>
                                    <div style={{
                                      width: 28, height: 28, borderRadius: 'var(--r-3)', flexShrink: 0,
                                      background: 'var(--notati-walnut)', color: 'var(--notati-paper)',
                                      display: 'flex', alignItems: 'center', justifyContent: 'center',
                                      fontSize: 12, fontWeight: 700
                                    }}>
                                      {ch.chapter_number}
                                    </div>
                                    <div style={{ minWidth: 0 }}>
                                      <span style={{ fontSize: 13, color: 'var(--fg-1)', fontWeight: 600 }}>
                                        {ch.chapter_title}
                                      </span>
                                      <span className="tag tag-bark" style={{ marginLeft: 8, fontSize: 10 }}>
                                        BD {Number(ch.price).toFixed(3)}
                                      </span>
                                      {ch.discounted_sales > 0 && (
                                        <span className="tag" style={{ marginLeft: 6, fontSize: 10,
                                              display: 'inline-flex', alignItems: 'center', gap: 3,
                                              background: 'rgba(122,155,107,.16)', color: 'var(--notati-forest)' }}>
                                          <Icons.Tag size={9}/> {ch.discounted_sales} with discount
                                        </span>
                                      )}
                                    </div>
                                  </div>
                                </td>
                                <td className="r" data-l="Sales">
                                  <span style={{ fontSize: 13, color: 'var(--fg-2)' }}>{ch.sales}</span>
                                </td>
                                <td className="r" data-l="Revenue">
                                  {ch.discounted_sales > 0 && ch.gross_revenue != null && Number(ch.gross_revenue) !== Number(ch.revenue) && (
                                    <span style={{ fontSize: 11, color: 'var(--fg-3)', textDecoration: 'line-through', marginRight: 6 }}>
                                      BD {Number(ch.gross_revenue).toFixed(3)}
                                    </span>
                                  )}
                                  <span style={{ fontSize: 13, color: 'var(--fg-2)' }}>BD {Number(ch.revenue).toFixed(3)}</span>
                                </td>
                              </tr>
                            );
                          });
                        }
                      });
                      // The rest of this college's courses wait behind a button.
                      rows.push(
                        <LoadMoreRow key={`more-${college}`} colSpan={3} indent={24}
                                     remaining={courseEntries.length - limit}
                                     onMore={() => setCourseLimit(m => ({ ...m, [college]: limit + INSIGHTS_PAGE }))}/>
                      );
                    }
                    return rows;
                  })}
                </tbody>
              </table>
            </div>
          </div>
        </section>
      )}
    </div>
  );
}

/* ============================================================
   Chapter Insights (admin)
   ============================================================ */
function LeakTrace() {
  const { toast } = useToast();
  const [code,   setCode]   = useStateAd('');
  const [busy,   setBusy]   = useStateAd(false);
  const [result, setResult] = useStateAd(null);   // { code, matches } once searched

  async function lookup() {
    const c = code.trim();
    if (!c) return;
    setBusy(true); setResult(null);
    try {
      setResult(await NotatiAPI.adminTrace(c));
    } catch (e) {
      toast.error('Lookup failed', e.message);
    } finally {
      setBusy(false);
    }
  }

  const matches = result && result.matches ? result.matches : [];

  return (
    <section className="panel">
      <div className="panel-head">
        <h3>Trace a leaked note</h3>
        <span style={{ font: 'var(--type-caption)', fontStyle: 'normal', fontSize: 12, color: 'var(--fg-3)' }}>
          Find who a shared PDF was downloaded by
        </span>
      </div>
      <div className="panel-body">
        <p className="sub" style={{ marginTop: 0 }}>
          Paste the code from the leaked PDF — it's in the file's properties/metadata,
          and tiled faintly across the pages as <strong>NT-XXXXXXXX</strong>. Either form works.
        </p>
        <div style={{ display: 'flex', gap: 8, maxWidth: 460 }}>
          <input value={code}
                 onChange={e => setCode(e.target.value)}
                 onKeyDown={e => { if (e.key === 'Enter') lookup(); }}
                 placeholder="e.g. 5KDV6FB3 or NT-5KDV6FB3"
                 style={{ flex: 1, padding: '10px 14px', borderRadius: 'var(--r-5)',
                          border: '1px solid var(--border-1)', background: 'var(--bg-section)',
                          color: 'var(--fg-1)', font: 'var(--type-body)', letterSpacing: '.05em' }}/>
          <button className="btn btn-primary" onClick={lookup} disabled={busy || !code.trim()}>
            {busy ? 'Searching…' : 'Trace'}
          </button>
        </div>

        {result && matches.length === 0 && (
          <div style={{ marginTop: 16, font: 'var(--type-body)', fontSize: 14, color: 'var(--fg-3)' }}>
            No student found for <strong>{result.code || code.trim().toUpperCase()}</strong>.
          </div>
        )}

        {matches.map((m, i) => (
          <div key={i} style={{ marginTop: 16, padding: '14px 16px', background: 'var(--bg-section)',
                                border: '1px solid var(--notati-crimson)', borderRadius: 'var(--r-5)' }}>
            <div style={{ font: 'var(--type-h3)', color: 'var(--fg-1)', fontWeight: 700 }}>
              {m.name || 'Unknown'} · {m.email || '-'}
            </div>
            <div style={{ font: 'var(--type-caption)', fontStyle: 'normal', fontSize: 13, color: 'var(--fg-2)', marginTop: 6 }}>
              {m.note || `Note #${m.note_id}`}
            </div>
            <div style={{ font: 'var(--type-caption)', fontStyle: 'normal', fontSize: 12, color: 'var(--fg-3)', marginTop: 6 }}>
              Code <strong>{m.code}</strong>
              {m.downloads ? ` · ${m.downloads} download${m.downloads !== 1 ? 's' : ''}` : ''}
              {m.last_seen ? ` · last ${fmtDate(m.last_seen)}` : ''}
              {m.source === 'recomputed' ? ' · (no download logged yet — matched by code)' : ''}
            </div>
          </div>
        ))}
      </div>
    </section>
  );
}

/* ============================================================
   Note views — how many times each chapter (free or paid) was
   opened/read, from the download log, ranked by opens.
   ============================================================ */
function NoteViews({ semester }) {
  const { toast } = useToast();
  const [rows,    setRows]    = useStateAd([]);
  const [loading, setLoading] = useStateAd(true);
  const [college, setCollege] = useStateAd('all');
  const [priceF,  setPriceF]  = useStateAd('all');
  // Server-side time window: YYYY-MM-DD calendar days, both ends inclusive.
  // Either can be left blank for an open-ended range; both blank = all time.
  const [from,    setFrom]    = useStateAd('');
  const [to,      setTo]      = useStateAd('');
  const [q,       setQ]       = useStateAd('');
  const [sortKey, setSortKey] = useStateAd('readers');
  const [sortDir, setSortDir] = useStateAd('desc');
  const [expanded, setExpanded] = useStateAd(() => new Set());
  // Courses drawn before 'Load more'. A new filter or sort starts from the top.
  const [shownCourses, setShownCourses] = useStateAd(INSIGHTS_PAGE);
  useEffectAd(() => { setShownCourses(INSIGHTS_PAGE); },
              [from, to, semester, college, priceF, q, sortKey, sortDir]);

  const hasRange = !!(from || to);
  // Today in the admin's own timezone — toISOString() would shift the date.
  const today = useMemoAd(() => {
    const d = new Date();
    return new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 10);
  }, []);

  // Refetches whenever the range changes — the counts are re-aggregated on the
  // server, so this is a real time filter, not a client-side hide. Typing into
  // a date field can fire several times, so a sequence number makes sure a slow
  // earlier response can't overwrite the newest one.
  const reqSeq = useRefAd(0);
  useEffectAd(() => {
    const seq = ++reqSeq.current;
    setLoading(true);
    NotatiAPI.getNoteViews(from, to, semester)
      .then(data => { if (seq === reqSeq.current) setRows(data); })
      .catch(e   => { if (seq === reqSeq.current) toast.error('Could not load views', e.message); })
      .finally(() => { if (seq === reqSeq.current) setLoading(false); });
  }, [from, to, semester]);

  const colleges = useMemoAd(() => {
    const seen = new Set();
    rows.forEach(r => { if (r.college) seen.add(r.college); });
    if (college !== 'all') seen.add(college);   // keep the active choice selectable
    return Array.from(seen).sort();
  }, [rows, college]);

  function toggleSort(key) {
    if (sortKey === key) setSortDir(d => (d === 'desc' ? 'asc' : 'desc'));
    else { setSortKey(key); setSortDir(key === 'course_name' ? 'asc' : 'desc'); }
  }

  const shown = useMemoAd(() => {
    const needle = q.trim().toLowerCase();
    const list = rows.filter(r => {
      if (priceF === 'free' && !r.is_free) return false;
      if (priceF === 'paid' && r.is_free) return false;
      if (college !== 'all' && r.college !== college) return false;
      if (needle && ![r.course_name, r.chapter_title, r.college]
            .some(s => (s || '').toLowerCase().includes(needle))) return false;
      return true;
    });
    const dir = sortDir === 'asc' ? 1 : -1;
    return list.slice().sort((a, b) => {
      // Free chapters have no purchase count — sort them below the numbers.
      const av = a[sortKey] == null ? -1 : a[sortKey];
      const bv = b[sortKey] == null ? -1 : b[sortKey];
      if (av === bv) return 0;
      return (av < bv ? -1 : 1) * dir;
    });
  }, [rows, college, priceF, q, sortKey, sortDir]);

  // Chapters folded into their course. A course's figures are its chapters'
  // added up — each student counted once per chapter, the way the numbers read
  // on the rows underneath, so the course line and the chapter lines agree.
  const grouped = useMemoAd(() => {
    const map = {};
    shown.forEach(r => {
      const key = r.course_name;
      if (!map[key]) map[key] = { course: key, college: r.college, chapters: [],
                                  readers: 0, opens: 0, students: 0, guests: 0,
                                  previews: 0, purchases: 0, hasPaid: false };
      const g = map[key];
      g.chapters.push(r);
      g.readers   += r.readers || 0;
      g.opens     += r.opens || 0;
      g.students  += r.students || 0;
      g.guests    += r.guests || 0;
      g.previews  += r.previews || 0;
      if (!r.is_free) { g.purchases += r.purchases || 0; g.hasPaid = true; }
    });
    const list = Object.values(map);
    list.forEach(g => g.chapters.sort((a, b) => a.chapter_number - b.chapter_number));
    const dir = sortDir === 'asc' ? 1 : -1;
    list.sort((a, b) => {
      if (sortKey === 'course_name') return a.course.localeCompare(b.course) * dir;
      return ((a[sortKey] || 0) - (b[sortKey] || 0)) * dir;
    });
    return list;
  }, [shown, sortKey, sortDir]);

  const totalReaders  = useMemoAd(() => shown.reduce((s, r) => s + (r.readers || 0), 0), [shown]);
  const totalOpens    = useMemoAd(() => shown.reduce((s, r) => s + r.opens, 0), [shown]);
  const totalGuests   = useMemoAd(() => shown.reduce((s, r) => s + (r.guests || 0), 0), [shown]);
  const totalPreviews = useMemoAd(() => shown.reduce((s, r) => s + (r.previews || 0), 0), [shown]);

  function toggleCourse(name) {
    setExpanded(prev => {
      const next = new Set(prev);
      if (next.has(name)) next.delete(name); else next.add(name);
      return next;
    });
  }
  // Highest-opens row, found independently of the sort, so the bar scale and the
  // "most opened" card stay right when you sort by another column.
  const topRow   = useMemoAd(() => shown.reduce((best, r) => (!best || (r.readers || 0) > (best.readers || 0) ? r : best), null), [shown]);
  const topCourse = useMemoAd(() => grouped.reduce((best, g) => (!best || g.readers > best.readers ? g : best), null), [grouped]);
  const topReaders = topCourse ? Math.max(topCourse.readers, 1) : 1;

  // Exports exactly what is on screen: the same date range, filters, search and
  // sort order. What you see is what lands in the spreadsheet.
  function exportCSV() {
    const range = from || to ? `${from || 'start'}_to_${to || today}` : 'all-time';
    downloadCSV(
      `notati-chapter-views-${range}.csv`,
      ['Course', 'Chapter', 'Title', 'College', 'Access', 'Price (BHD)',
       'Readers', 'Total opens', 'Students', 'Guests', 'Previews', 'Purchases'],
      shown.map(r => [
        r.course_name, r.chapter_number, r.chapter_title, r.college,
        r.is_free ? 'Free' : 'Paid',
        r.is_free ? 0 : Number(r.price),
        r.readers || 0, r.opens, r.students, r.guests || 0, r.previews || 0,
        // Free chapters are never bought — blank, not 0, so it reads as "n/a".
        r.purchases == null ? '' : r.purchases,
      ]),
    );
    toast.success('Exported', `${shown.length} chapter${shown.length === 1 ? '' : 's'} saved as CSV.`);
  }

  const sortArrow = key => (sortKey === key ? (sortDir === 'desc' ? ' ↓' : ' ↑') : '');
  const thSort = (key, width) => ({
    className: 'r',
    onClick: () => toggleSort(key),
    title: 'Click to sort',
    style: { width, cursor: 'pointer', userSelect: 'none',
             color: sortKey === key ? 'var(--fg-1)' : undefined },
  });

  // Only block the whole panel on the very first load. After that the filter bar
  // stays on screen, so a window that returns nothing can always be widened again.
  if (loading && rows.length === 0) return <PageLoader rows={5}/>;

  return (
    <div>
      {/* Summary cards */}
      <div style={{ display: 'flex', gap: 16, marginBottom: 24, flexWrap: 'wrap' }}>
        {[
          { label: 'Readers',          value: String(totalReaders),
            sub: `${totalOpens} open${totalOpens === 1 ? '' : 's'} in total`, color: 'var(--notati-walnut)' },
          { label: 'Guests',           value: String(totalGuests),   sub: 'no account (free only)', color: 'var(--notati-amber)' },
          { label: 'Previews',         value: String(totalPreviews), sub: 'blurred samples looked at', color: 'var(--notati-bark)' },
          { label: 'Chapters read',    value: String(shown.length),  sub: `across ${grouped.length} course${grouped.length === 1 ? '' : 's'}`, color: 'var(--notati-forest)' },
          { label: 'Most read',        value: topRow ? String(topRow.readers || 0) : '0',
            sub: topRow ? `${topRow.course_name} Ch.${topRow.chapter_number}` : '-', color: 'var(--fg-1)' },
        ].map(card => (
          <div key={card.label} style={{ flex: 1, minWidth: 160, background: 'var(--bg-section)',
                        border: '1px solid var(--border-1)', borderRadius: 'var(--r-5)', padding: '16px 20px' }}>
            <div style={{ fontSize: 11, color: 'var(--fg-3)', fontWeight: 600,
                          textTransform: 'uppercase', letterSpacing: '.06em', marginBottom: 6 }}>
              {card.label}
            </div>
            <div style={{ fontSize: 26, fontWeight: 800, color: card.color, lineHeight: 1 }}>
              {card.value}
            </div>
            <div style={{ fontSize: 12, color: 'var(--fg-3)', marginTop: 6 }}>{card.sub}</div>
          </div>
        ))}
      </div>

      {/* Filter bar */}
      <div style={{ display: 'flex', gap: 12, flexWrap: 'wrap', alignItems: 'center', marginBottom: 16 }}>
        <div className="date-range">
          <span className="dr-label">From</span>
          <input type="date" value={from} max={to || today} aria-label="Opens from date"
                 onChange={e => setFrom(e.target.value)}/>
          <span style={{ color: 'var(--fg-3)' }}>→</span>
          <span className="dr-label">To</span>
          <input type="date" value={to} min={from || undefined} max={today} aria-label="Opens to date"
                 onChange={e => setTo(e.target.value)}/>
        </div>
        {hasRange && (
          <button className="btn btn-ghost btn-sm" onClick={() => { setFrom(''); setTo(''); }}>
            All time
          </button>
        )}
        <select className="filter-select" value={college} onChange={e => setCollege(e.target.value)}>
          <option value="all">All colleges</option>
          {colleges.map(c => <option key={c} value={c}>{c}</option>)}
        </select>
        <select className="filter-select" value={priceF} onChange={e => setPriceF(e.target.value)}>
          <option value="all">Free and paid</option>
          <option value="free">Free only</option>
          <option value="paid">Paid only</option>
        </select>
        <div className="search-mini" style={{ fontSize: 14, flex: '1 1 220px', minWidth: 190 }}>
          <Icons.Search size={16} style={{ color: 'var(--fg-3)' }}/>
          <input value={q} onChange={e => setQ(e.target.value)}
                 placeholder="Search chapter or course…"/>
          {q && (
            <button onClick={() => setQ('')}
                    style={{ background: 'none', border: 'none', cursor: 'pointer',
                             color: 'var(--fg-3)', padding: '0 4px', lineHeight: 1 }}>
              <Icons.Close size={14}/>
            </button>
          )}
        </div>
        <button className="btn btn-soft btn-sm" onClick={exportCSV} disabled={!shown.length}
                title="Download these rows as a spreadsheet">
          <Icons.Download size={15}/> Export CSV
        </button>
      </div>

      {loading ? (
        <PageLoader rows={4}/>
      ) : rows.length === 0 ? (
        <EmptyState
          title={hasRange || semester ? 'No opens in this period' : 'No opens yet'}
          message={hasRange || semester
            ? 'Nothing was opened or previewed by a student in this window. Widen the dates or pick "All semesters". Your own opens as admin are never counted — sign in as a student to see one appear.'
            : 'This fills in as chapters get opened. Every read or download is counted here — by logged-in students and by guests with no account (guests can only open free chapters). A look at a paid chapter\'s blurred sample counts as a preview, not an open. Your own opens as admin are never counted.'}/>
      ) : shown.length === 0 ? (
        <EmptyState title="No matches" message="Try a different filter or search term."/>
      ) : (
        <section className="panel">
          <div className="panel-head" style={{ justifyContent: 'flex-end', gap: 8 }}>
            <button className="btn btn-soft btn-sm"
                    onClick={() => setExpanded(new Set(grouped.map(g => g.course)))}>
              Expand all
            </button>
            <button className="btn btn-soft btn-sm" onClick={() => setExpanded(new Set())}>
              Collapse all
            </button>
          </div>
          <div className="panel-body flush">
            <div className="scroll-table">
              <table className="tbl">
                <thead>
                  <tr>
                    <th onClick={() => toggleSort('course_name')} title="Click to sort"
                        style={{ cursor: 'pointer', userSelect: 'none',
                                 color: sortKey === 'course_name' ? 'var(--fg-1)' : undefined }}>
                      Course{sortArrow('course_name')}
                    </th>
                    <th {...thSort('readers', 120)}
                        title="People who read it — each student counted once per chapter, however many times they opened it. Click to sort">
                      Readers{sortArrow('readers')}
                    </th>
                    <th {...thSort('students', 90)}>Students{sortArrow('students')}</th>
                    <th {...thSort('guests', 90)}
                        title="Readers with no account, counted by device. Click to sort">
                      Guests{sortArrow('guests')}
                    </th>
                    <th {...thSort('previews', 90)} title="Looks at the blurred sample — what a student can do with a paid chapter before buying it. Click to sort">
                      Previews{sortArrow('previews')}
                    </th>
                    <th {...thSort('purchases', 100)}>Purchases{sortArrow('purchases')}</th>
                  </tr>
                </thead>
                <tbody>
                  {grouped.slice(0, shownCourses).map(g => {
                    const open = expanded.has(g.course);
                    const rows = [
                      <tr key={`c-${g.course}`} onClick={() => toggleCourse(g.course)}
                          style={{ cursor: 'pointer', background: 'var(--bg-section)' }}>
                        <td data-l="Course">
                          <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
                            <span style={{ fontSize: 11, color: 'var(--fg-3)', width: 14,
                                           textAlign: 'center', flexShrink: 0, userSelect: 'none' }}>
                              {open ? '▾' : '▸'}
                            </span>
                            <span style={{ fontWeight: 700, fontSize: 14, color: 'var(--fg-1)' }}>{g.course}</span>
                            <span style={{ fontSize: 12, color: 'var(--fg-3)' }}>
                              · {g.chapters.length} chapter{g.chapters.length !== 1 ? 's' : ''} · {g.college}
                            </span>
                          </div>
                        </td>
                        <td className="r" data-l="Readers">
                          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'flex-end', gap: 8 }}>
                            <div style={{ flex: '0 1 70px', height: 6, borderRadius: 999, background: 'var(--border-1)',
                                          overflow: 'hidden', maxWidth: 70 }}>
                              <div style={{ width: `${Math.max(6, (g.readers / topReaders) * 100)}%`, height: '100%',
                                            background: 'var(--notati-walnut)' }}/>
                            </div>
                            <strong style={{ color: 'var(--fg-1)' }}>{g.readers}</strong>
                          </div>
                          <div style={{ fontSize: 11, color: 'var(--fg-3)', marginTop: 2 }}>
                            {g.opens} open{g.opens === 1 ? '' : 's'}
                          </div>
                        </td>
                        <td className="r" data-l="Students" style={{ color: 'var(--fg-2)', fontWeight: 700 }}>{g.students}</td>
                        <td className="r" data-l="Guests"
                            style={{ color: g.guests ? 'var(--notati-amber)' : 'var(--fg-3)', fontWeight: g.guests ? 700 : 400 }}>
                          {g.guests}
                        </td>
                        <td className="r" data-l="Previews"
                            style={{ color: g.previews ? 'var(--fg-1)' : 'var(--fg-3)', fontWeight: g.previews ? 700 : 400 }}>
                          {g.previews}
                        </td>
                        <td className="r" data-l="Purchases"
                            style={{ color: g.purchases ? 'var(--fg-1)' : 'var(--fg-3)', fontWeight: g.purchases ? 700 : 400 }}>
                          {g.hasPaid ? g.purchases : ''}
                        </td>
                      </tr>
                    ];
                    if (open) g.chapters.forEach(r => rows.push(
                      <tr key={r.id}>
                        <td data-l="Chapter">
                          <div style={{ display: 'flex', alignItems: 'center', gap: 10, paddingLeft: 24, flexWrap: 'wrap' }}>
                            <div style={{
                              width: 28, height: 28, borderRadius: 'var(--r-3)', flexShrink: 0,
                              background: r.is_free ? 'var(--notati-forest)' : 'var(--notati-amber)',
                              color: '#fff', display: 'flex', alignItems: 'center',
                              justifyContent: 'center', fontSize: 12, fontWeight: 700
                            }}>
                              {r.chapter_number}
                            </div>
                            <div style={{ minWidth: 0 }}>
                              <span style={{ fontSize: 13, color: 'var(--fg-1)', fontWeight: 600 }}>
                                {r.chapter_title}
                              </span>
                              <span className="tag" style={{ marginLeft: 8, fontSize: 10, textTransform: 'uppercase',
                                    letterSpacing: '.04em', fontWeight: 700, padding: '2px 8px', borderRadius: 999,
                                    background: r.is_free ? 'var(--notati-forest)' : 'var(--notati-amber)', color: '#fff' }}>
                                {r.is_free ? 'Free' : 'Paid'}
                              </span>
                            </div>
                          </div>
                        </td>
                        <td className="r" data-l="Readers">
                          <strong style={{ color: 'var(--fg-1)' }}>{r.readers || 0}</strong>
                          {r.opens !== (r.readers || 0) && (
                            <span style={{ fontSize: 11, color: 'var(--fg-3)', marginLeft: 6 }}>
                              {r.opens} opens
                            </span>
                          )}
                        </td>
                        <td className="r" data-l="Students" style={{ color: 'var(--fg-2)' }}>{r.students}</td>
                        <td className="r" data-l="Guests"
                            style={{ color: r.guests ? 'var(--notati-amber)' : 'var(--fg-3)', fontWeight: r.guests ? 700 : 400 }}>
                          {r.guests || 0}
                        </td>
                        <td className="r" data-l="Previews"
                            style={{ color: r.previews ? 'var(--fg-1)' : 'var(--fg-3)', fontWeight: r.previews ? 700 : 400 }}>
                          {r.previews || 0}
                        </td>
                        {/* Free chapters are never bought, so their cell stays blank. */}
                        <td className="r" data-l="Purchases"
                            style={{ color: r.purchases ? 'var(--fg-1)' : 'var(--fg-3)',
                                     fontWeight: r.purchases ? 700 : 400 }}>
                          {r.purchases == null ? '' : r.purchases}
                        </td>
                      </tr>
                    ));
                    return rows;
                  })}
                  <LoadMoreRow colSpan={6} remaining={grouped.length - shownCourses}
                               onMore={() => setShownCourses(n => n + INSIGHTS_PAGE)}/>
                </tbody>
              </table>
            </div>
          </div>
        </section>
      )}
    </div>
  );
}


/* ============================================================
   Sales record — download the whole history as a spreadsheet
   Numbers opens .xlsx natively, so the file works on Mac, iPhone
   and iPad without converting anything.
   ============================================================ */
function SalesRecord() {
  const { toast } = useToast();
  const [data,    setData]    = useStateAd({ current: null, semesters: [] });
  const [loading, setLoading] = useStateAd(true);
  const [busy,    setBusy]    = useStateAd(false);
  const [adding,  setAdding]  = useStateAd('');
  const [busyId,  setBusyId]  = useStateAd(null);

  function load() {
    return NotatiAPI.getSemesters()
      .then(setData).catch(e => toast.error('Could not load semesters', e.message))
      .finally(() => setLoading(false));
  }
  useEffectAd(() => { load(); }, []);

  async function download() {
    setBusy(true);
    try {
      await NotatiAPI.downloadSalesWorkbook();
      toast.success('Downloaded', 'Open it in Numbers — every sheet is in there.');
    } catch (e) {
      toast.error('Could not build the workbook', e.message);
    } finally {
      setBusy(false);
    }
  }

  async function setCurrent(s) {
    setBusyId(s.id);
    try {
      await NotatiAPI.updateSemester(s.id, { is_current: true });
      await load();
      toast.success('Switched', `New sales now file under ${s.label}.`);
    } catch (e) {
      toast.error('Could not switch', e.message);
    } finally { setBusyId(null); }
  }

  async function setStart(s, value) {
    try {
      await NotatiAPI.updateSemester(s.id, { starts_on: value || null });
      await load();
    } catch (e) { toast.error('Could not save the date', e.message); }
  }

  async function addSemester(e) {
    e.preventDefault();
    const label = adding.trim();
    if (!label) return;
    try {
      await NotatiAPI.createSemester({ label, is_summer: /summer/i.test(label) });
      setAdding('');
      await load();
      toast.success('Added', `${label} is ready to switch to.`);
    } catch (e2) { toast.error('Could not add it', e2.message); }
  }

  async function remove(s) {
    if (!confirm(`Delete ${s.label}? This only works if nothing was sold in it.`)) return;
    setBusyId(s.id);
    try {
      await NotatiAPI.deleteSemester(s.id);
      await load();
    } catch (e) { toast.error('Could not delete', e.message); }
    finally { setBusyId(null); }
  }

  if (loading) return <PageLoader rows={4}/>;
  const current = data.current;

  return (
    <div>
      {/* Download */}
      <section className="panel" style={{ marginBottom: 20 }}>
        <div className="panel-body" style={{ display: 'flex', gap: 20, alignItems: 'center',
                                             flexWrap: 'wrap' }}>
          <div style={{ flex: '1 1 320px', minWidth: 260 }}>
            <h3 style={{ margin: '0 0 6px', fontSize: 17 }}>Sales record workbook</h3>
            <p style={{ margin: 0, color: 'var(--fg-2)', fontSize: 13, lineHeight: 1.6 }}>
              Every sale, semester, course and chapter in one spreadsheet — plus your
              original hand-kept record. Built fresh each time you download it, so it's
              always current. Numbers opens it directly on Mac, iPhone and iPad.
            </p>
          </div>
          <button className="btn btn-primary" onClick={download} disabled={busy}>
            <Icons.Download size={16}/> {busy ? 'Building…' : 'Download workbook'}
          </button>
        </div>
      </section>

      {/* Current semester */}
      <section className="panel">
        <div className="panel-head">
          <div>
            <h3 style={{ margin: 0, fontSize: 16 }}>Semesters</h3>
            <p className="sub" style={{ margin: '4px 0 0' }}>
              New sales file under the semester marked <strong>Current</strong>. Set a start
              date and the switch happens on its own that morning.
            </p>
          </div>
        </div>
        <div className="panel-body flush">
          <div className="scroll-table">
            <table className="tbl">
              <thead>
                <tr>
                  <th>Semester</th>
                  <th style={{ width: 90 }}>Summer</th>
                  <th className="r" style={{ width: 110 }}>Chapters sold</th>
                  <th style={{ width: 170 }}>Starts on</th>
                  <th style={{ width: 150 }}></th>
                </tr>
              </thead>
              <tbody>
                {data.semesters.map(s => (
                  <tr key={s.id} style={s.is_current ? { background: 'var(--bg-section)' } : null}>
                    <td data-l="Semester">
                      <span style={{ fontWeight: s.is_current ? 700 : 500,
                                     color: 'var(--fg-1)' }}>{s.label}</span>
                      {s.is_current && (
                        <span style={{ marginLeft: 8, fontSize: 11, fontWeight: 700,
                                       padding: '2px 8px', borderRadius: 999,
                                       background: 'var(--notati-forest)', color: '#fff',
                                       textTransform: 'uppercase', letterSpacing: '.04em' }}>
                          Current
                        </span>
                      )}
                    </td>
                    <td data-l="Summer" style={{ color: 'var(--fg-3)' }}>
                      {s.is_summer ? 'Yes' : ''}
                    </td>
                    <td className="r" data-l="Chapters sold"
                        style={{ color: s.sales_count ? 'var(--fg-1)' : 'var(--fg-3)',
                                 fontWeight: s.sales_count ? 700 : 400 }}>
                      {s.sales_count || ''}
                    </td>
                    <td data-l="Starts on">
                      <input type="date" className="date-cell" value={s.starts_on || ''}
                             onChange={e => setStart(s, e.target.value)}/>
                    </td>
                    <td data-l="">
                      <div style={{ display: 'flex', gap: 6, justifyContent: 'flex-end' }}>
                        {!s.is_current && (
                          <button className="btn btn-soft btn-sm" disabled={busyId === s.id}
                                  onClick={() => setCurrent(s)}>Make current</button>
                        )}
                        {!s.is_current && !s.sales_count && (
                          <button className="btn btn-danger btn-sm" disabled={busyId === s.id}
                                  onClick={() => remove(s)} title="Delete">
                            <Icons.Trash size={15}/>
                          </button>
                        )}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <form onSubmit={addSemester}
                style={{ display: 'flex', gap: 8, padding: '14px 16px', flexWrap: 'wrap',
                         borderTop: '1px solid var(--border-1)' }}>
            <input className="date-cell" value={adding} onChange={e => setAdding(e.target.value)}
                   placeholder="Semester 13" style={{ flex: '1 1 200px', maxWidth: 260 }}/>
            <button className="btn btn-soft btn-sm" type="submit" disabled={!adding.trim()}>
              <Icons.Plus size={15}/> Add semester
            </button>
          </form>
        </div>
      </section>

      {current && (
        <p style={{ marginTop: 14, fontSize: 13, color: 'var(--fg-3)', lineHeight: 1.7 }}>
          Sales placed right now are filed under <strong>{current.label}</strong>. A sale keeps
          the semester it was placed in — marking an old order paid never moves it into the
          current term.
        </p>
      )}
    </div>
  );
}


function ChapterInsights() {
  const [insightsTab,  setInsightsTab]  = useStateAd('views');
  const [salesData,    setSalesData]    = useStateAd(null);
  const [loadingSales, setLoadingSales] = useStateAd(false);
  // One semester picker shared by Views and Sales, so switching tabs keeps you
  // looking at the same term. '' means every semester at once. It opens on
  // 'current', which the server understands by itself — so the tabs fetch
  // straight away, side by side with the semester list, instead of waiting
  // for the list just to learn the current term's id.
  const [semester,     setSemester]     = useStateAd('current');
  const [semesters,    setSemesters]    = useStateAd([]);

  useEffectAd(() => {
    NotatiAPI.getSemesters()
      .then(d => setSemesters(d.semesters || []))
      .catch(() => {});
  }, []);

  // The current term is offered as 'current' rather than its id, so picking
  // it from the list is the same choice the page opened on and refetches nothing.
  const optionValue = x => (x.is_current ? 'current' : String(x.id));

  // Refetch whenever the tab opens or the semester changes — the totals are
  // recomputed on the server, so this is a real filter, not a client-side hide.
  useEffectAd(() => {
    if (insightsTab !== 'sales') return;
    setLoadingSales(true);
    NotatiAPI.getSalesData(semester)
      .then(setSalesData).catch(() => {})
      .finally(() => setLoadingSales(false));
  }, [insightsTab, semester]);

  const scoped = insightsTab === 'views' || insightsTab === 'sales';
  const current = semesters.find(x => x.is_current);

  return (
    <div>
      <div className="page-head">
        <div className="ttl">
          <h1>Insights</h1>
          <p className="sub">
            See how often each chapter is opened, how many students bought it, and track revenue.
            {current && <> Currently selling in <strong>{current.label}</strong>.</>}
          </p>
        </div>
        <div className="actions">
          <div className="filters" style={{ margin: 0 }}>
            {scoped && (
              <select className="filter-select" value={semester}
                      title="Show one semester at a time"
                      onChange={e => setSemester(e.target.value)}>
                <option value="">All semesters</option>
                {semesters.length === 0 && <option value="current">Current semester</option>}
                {semesters.map(x => (
                  <option key={x.id} value={optionValue(x)}>
                    {x.label}{x.is_current ? ' — current' : ''}
                  </option>
                ))}
              </select>
            )}
            {[
              { id: 'views',  label: 'Views' },
              { id: 'sales',  label: 'Sales' },
              { id: 'record', label: 'Record' },
              { id: 'trace',  label: 'Leak trace' },
            ].map(t => (
              <button key={t.id}
                      className={`btn btn-sm ${insightsTab === t.id ? 'btn-primary' : 'btn-soft'}`}
                      onClick={() => setInsightsTab(t.id)}>
                {t.label}
              </button>
            ))}
          </div>
        </div>
      </div>

      {insightsTab === 'trace' && <LeakTrace/>}

      {insightsTab === 'views' && <NoteViews semester={semester}/>}

      {insightsTab === 'sales' && (
        <SalesView salesData={salesData} loading={loadingSales}
                   semesterLabel={(semesters.find(x => optionValue(x) === semester) || {}).label}/>
      )}

      {insightsTab === 'record' && <SalesRecord/>}
    </div>
  );
}

/* ============================================================
   Discounts manager — create % codes, set validity window + caps
   ============================================================ */
function _discountStatus(d) {
  const now = Date.now();
  if (!d.active) return { label: 'Inactive', tone: 'var(--fg-3)' };
  if (d.valid_from && now < new Date(d.valid_from).getTime())
    return { label: 'Scheduled', tone: 'var(--notati-amber)' };
  if (d.valid_until && now > new Date(d.valid_until).getTime())
    return { label: 'Expired', tone: 'var(--notati-crimson)' };
  if (d.max_uses != null && d.uses_count >= d.max_uses)
    return { label: 'Used up', tone: 'var(--notati-crimson)' };
  return { label: 'Active', tone: 'var(--notati-forest)' };
}

/* The reserved-students list as an array, whatever shape it arrives in. The
   server stores and returns a list, but the create form posts a free-typed
   string, and a page that renders straight from a response should not be one
   unexpected shape away from showing nothing at all. */
function _discountEmails(d) {
  const raw = d && d.allowed_emails;
  if (Array.isArray(raw)) return raw;
  if (typeof raw === 'string') return raw.split(/[,;\s]+/).filter(Boolean);
  return [];
}

/* A code's fields as the form holds them. Shared by "New code" and the edit
   dialog so the two can never drift apart — one set of fields, one payload. */
const _BLANK_DISCOUNT = {
  code: '', kind: 'percent', percent: '', amount: '',
  minSpend: '', emails: '', from: '', until: '', maxUses: '',
};

/* An ISO timestamp as a <input type="datetime-local"> value, in the admin's own
   timezone — toISOString() would shift it by the UTC offset and quietly move a
   code's window by a few hours every time it was edited. */
function _toLocalInput(iso) {
  if (!iso) return '';
  const d = new Date(iso);
  if (isNaN(d.getTime())) return '';
  return new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
}

function _discountToForm(d) {
  return {
    code: d.code || '',
    kind: d.kind === 'amount' ? 'amount' : 'percent',
    percent: d.percent ? String(d.percent) : '',
    amount: Number(d.amount) > 0 ? Number(d.amount).toFixed(3) : '',
    minSpend: Number(d.min_subtotal) > 0 ? Number(d.min_subtotal).toFixed(3) : '',
    emails: _discountEmails(d).join(', '),
    from: _toLocalInput(d.valid_from),
    until: _toLocalInput(d.valid_until),
    maxUses: d.max_uses != null ? String(d.max_uses) : '',
  };
}

function _discountPayload(v) {
  return {
    code: v.code.trim().toUpperCase(),
    kind: v.kind,
    // Only the one that applies carries a value, so a code can never be read
    // as both a percentage and a flat sum.
    percent: v.kind === 'percent' ? parseInt(v.percent, 10) : 0,
    amount:  v.kind === 'amount'  ? Number(v.amount).toFixed(3) : '0.000',
    min_subtotal: v.minSpend ? Number(v.minSpend).toFixed(3) : null,
    allowed_emails: v.emails.trim(),
    valid_from:  v.from  ? new Date(v.from).toISOString()  : null,
    valid_until: v.until ? new Date(v.until).toISOString() : null,
    max_uses:    v.maxUses ? parseInt(v.maxUses, 10) : null,
  };
}

/* Returns an error to show, or null when the form is good to send. */
function _discountFormError(v) {
  if (!v.code.trim()) return 'Type a code first.';
  if (v.kind === 'percent') {
    const p = parseInt(v.percent, 10);
    if (!(p >= 1 && p <= 100)) return 'Percent must be between 1 and 100.';
  } else if (!(Number(v.amount) > 0)) {
    return 'Set how many dinars come off.';
  }
  if (v.from && v.until && new Date(v.until) < new Date(v.from))
    return '“Valid until” must be after “valid from”.';
  return null;
}

const _DISCOUNT_INPUT = {
  width: '100%', padding: '10px 12px', borderRadius: 'var(--r-5)',
  border: '1px solid var(--border-1)', background: 'var(--bg-section)',
  color: 'var(--fg-1)', font: 'var(--type-body)', fontSize: 14,
};

function DiscountFields({ v, set, lockCode }) {
  return (
    <>
      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(160px, 1fr))', gap: 14 }}>
        <div className="field">
          <label>Code</label>
          <input value={v.code} disabled={lockCode}
                 onChange={e => set({ code: e.target.value.toUpperCase() })}
                 placeholder="WELCOME10"
                 style={{ ..._DISCOUNT_INPUT, letterSpacing: '.05em',
                          opacity: lockCode ? .6 : 1 }}/>
        </div>
        <div className="field">
          <label>Discount type</label>
          <select value={v.kind} onChange={e => set({ kind: e.target.value })} style={_DISCOUNT_INPUT}>
            <option value="percent">Percentage off</option>
            <option value="amount">Fixed amount off (BD)</option>
          </select>
        </div>
        {v.kind === 'percent' ? (
          <div className="field">
            <label>Discount %</label>
            <input type="number" min="1" max="100" value={v.percent}
                   onChange={e => set({ percent: e.target.value })} placeholder="10"
                   style={_DISCOUNT_INPUT}/>
          </div>
        ) : (
          <div className="field">
            <label>Amount off (BD)</label>
            <input type="number" min="0.001" step="0.001" value={v.amount}
                   onChange={e => set({ amount: e.target.value })} placeholder="1.000"
                   style={_DISCOUNT_INPUT}/>
          </div>
        )}
        <div className="field">
          <label>Minimum spend (BD) <span style={{ color: 'var(--fg-3)' }}>(optional)</span></label>
          <input type="number" min="0" step="0.001" value={v.minSpend}
                 onChange={e => set({ minSpend: e.target.value })} placeholder="No minimum"
                 style={_DISCOUNT_INPUT}/>
        </div>
        <div className="field">
          <label>Valid from <span style={{ color: 'var(--fg-3)' }}>(optional)</span></label>
          <input type="datetime-local" value={v.from}
                 onChange={e => set({ from: e.target.value })} style={_DISCOUNT_INPUT}/>
        </div>
        <div className="field">
          <label>Valid until <span style={{ color: 'var(--fg-3)' }}>(optional)</span></label>
          <input type="datetime-local" value={v.until}
                 onChange={e => set({ until: e.target.value })} style={_DISCOUNT_INPUT}/>
          {v.until && new Date(v.until) < new Date() && (
            <div style={{ fontSize: 12, color: 'var(--notati-amber)', marginTop: 4 }}>
              This date has passed — the code stays expired until you change or clear it.
            </div>
          )}
        </div>
        <div className="field">
          <label>Max total uses <span style={{ color: 'var(--fg-3)' }}>(optional)</span></label>
          <input type="number" min="1" value={v.maxUses}
                 onChange={e => set({ maxUses: e.target.value })} placeholder="Unlimited"
                 style={_DISCOUNT_INPUT}/>
        </div>
      </div>
      <div className="field" style={{ marginTop: 14 }}>
        <label>Only for these students <span style={{ color: 'var(--fg-3)' }}>(optional)</span></label>
        <textarea value={v.emails} onChange={e => set({ emails: e.target.value })} rows={2}
                  placeholder="sara@gmail.com, omar@gmail.com — leave empty for everyone"
                  style={{ ..._DISCOUNT_INPUT, resize: 'vertical', fontFamily: 'inherit' }}/>
        <div style={{ fontSize: 12, color: 'var(--fg-3)', marginTop: 4 }}>
          Separate with commas, spaces or new lines. An email with no account yet still
          works — the code opens for them as soon as they register.
        </div>
      </div>
    </>
  );
}

/* What the code will do, in a sentence, before it is saved. */
function DiscountSummary({ v }) {
  const bit = v.kind === 'amount'
    ? (Number(v.amount) > 0 ? `BD ${Number(v.amount).toFixed(3)} off` : '')
    : (Number(v.percent) > 0 ? `${parseInt(v.percent, 10)}% off` : '');
  if (!bit) return null;
  return (
    <span style={{ fontSize: 12, color: 'var(--fg-3)' }}>
      {bit}
      {v.minSpend ? `, on baskets of BD ${Number(v.minSpend).toFixed(3)} or more` : ''}.
      {v.kind === 'amount' ? ' A basket smaller than the discount simply becomes free.' : ''}
    </span>
  );
}

function EditDiscountModal({ open, discount, onClose, onSaved }) {
  const { toast } = useToast();
  const [v, setV]       = useStateAd(_BLANK_DISCOUNT);
  const [saving, setSaving] = useStateAd(false);
  const [err, setErr]   = useStateAd('');

  useEffectAd(() => {
    if (open && discount) { setV(_discountToForm(discount)); setErr(''); }
  }, [open, discount]);

  if (!open || !discount) return null;
  const set = patch => setV(prev => ({ ...prev, ...patch }));

  async function save() {
    const problem = _discountFormError(v);
    if (problem) { setErr(problem); return; }
    setSaving(true); setErr('');
    try {
      const updated = await NotatiAPI.updateDiscount(discount.id, _discountPayload(v));
      onSaved(updated);
      toast.success('Code updated', `${updated.code} · ${updated.label}`);
      if ((updated.unknown_emails || []).length) {
        toast.info('No account yet',
          `${updated.unknown_emails.join(', ')} — the code opens for them once they register.`);
      }
      onClose();
    } catch (e) {
      setErr(e.message || 'Could not save.');
    } finally {
      setSaving(false);
    }
  }

  return (
    <Modal open={open} onClose={onClose} size="lg"
           title={`Edit ${discount.code}`}
           subtitle={discount.uses_count > 0
             ? `Used ${discount.uses_count} time${discount.uses_count === 1 ? '' : 's'} already — those orders keep the discount they were given.`
             : 'Not used yet.'}
           footer={
             <>
               <button className="btn btn-ghost" onClick={onClose} disabled={saving}>Cancel</button>
               <button className="btn btn-primary" onClick={save} disabled={saving}>
                 {saving ? 'Saving…' : 'Save changes'} <Icons.Check size={15}/>
               </button>
             </>
           }>
      <DiscountFields v={v} set={set}/>
      <div style={{ marginTop: 14 }}><DiscountSummary v={v}/></div>
      {err ? <div className="err" style={{ marginTop: 12 }}>{err}</div> : null}
    </Modal>
  );
}

function DiscountsManager() {
  const { toast } = useToast();
  const [codes,   setCodes]   = useStateAd([]);
  const [loading, setLoading] = useStateAd(true);
  const [busyId,  setBusyId]  = useStateAd(null);
  const [editing, setEditing] = useStateAd(null);

  const [form,   setForm]   = useStateAd(_BLANK_DISCOUNT);
  const [saving, setSaving] = useStateAd(false);
  const setField = patch => setForm(prev => ({ ...prev, ...patch }));

  function load() {
    setLoading(true);
    NotatiAPI.getDiscounts()
      .then(c => { setCodes(c); setLoading(false); })
      .catch(e => { toast.error('Could not load codes', e.message); setLoading(false); });
  }
  useEffectAd(load, []);

  function replace(updated) {
    setCodes(prev => prev.map(x => x.id === updated.id ? { ...x, ...updated } : x));
  }

  async function create(e) {
    e.preventDefault();
    const problem = _discountFormError(form);
    if (problem) { toast.error('Check the form', problem); return; }
    setSaving(true);
    try {
      const created = await NotatiAPI.createDiscount({ ..._discountPayload(form), active: true });
      setCodes(prev => [created, ...prev]);
      setForm(_BLANK_DISCOUNT);
      toast.success('Code created', `${created.code} · ${created.label}`);
      if ((created.unknown_emails || []).length) {
        toast.info('No account yet',
          `${created.unknown_emails.join(', ')} — the code will work once they register.`);
      }
    } catch (err) {
      toast.error('Could not create', err.message);
    } finally {
      setSaving(false);
    }
  }

  async function toggleActive(d) {
    setBusyId(d.id);
    try {
      replace(await NotatiAPI.updateDiscount(d.id, { active: !d.active }));
    } catch (err) {
      toast.error('Update failed', err.message);
    } finally { setBusyId(null); }
  }

  /* Bring a code that has run out back to life. "Expired" is an end date in the
     past and "Used up" is a uses cap that has been reached — neither of which
     the Enable switch touches, so clear whichever is blocking it. */
  async function reactivate(d) {
    const st = _discountStatus(d);
    const expired = st.label === 'Expired';
    const usedUp  = st.label === 'Used up';
    const what = expired ? 'clear its end date' : 'remove its uses cap';
    if (!window.confirm(`Reactivate ${d.code}? This will ${what} and switch it back on. Use Edit if you want a new date or cap instead.`)) return;
    setBusyId(d.id);
    try {
      const patch = { active: true };
      if (expired) patch.valid_until = null;
      if (usedUp)  patch.max_uses = null;
      replace(await NotatiAPI.updateDiscount(d.id, patch));
      toast.success('Code reactivated', `${d.code} is usable again.`);
    } catch (err) {
      toast.error('Could not reactivate', err.message);
    } finally { setBusyId(null); }
  }

  async function remove(d) {
    if (!window.confirm(`Delete code ${d.code}? Students who already used it keep their discount; the code just stops working.`)) return;
    setBusyId(d.id);
    try {
      await NotatiAPI.deleteDiscount(d.id);
      setCodes(prev => prev.filter(x => x.id !== d.id));
      toast.info('Code deleted', d.code);
    } catch (err) {
      toast.error('Delete failed', err.message);
    } finally { setBusyId(null); }
  }

  return (
    <div>
      <div className="page-head">
        <div className="ttl">
          <h1>Discount codes</h1>
          <p className="sub">
            Take off a percentage or a flat sum in dinars. Optionally require a minimum
            spend, reserve the code for named students, set a date window and a total-uses cap.
            Each student can use a code only once. The code a student used shows on their order and in their WhatsApp message.
          </p>
        </div>
      </div>

      <section className="panel" style={{ marginBottom: 20 }}>
        <div className="panel-head"><h3>New code</h3></div>
        <form className="panel-body" onSubmit={create}>
          <DiscountFields v={form} set={setField}/>
          <div style={{ marginTop: 16, display: 'flex', alignItems: 'center', gap: 12, flexWrap: 'wrap' }}>
            <button type="submit" className="btn btn-primary" disabled={saving}>
              <Icons.Plus size={16}/> {saving ? 'Creating…' : 'Create code'}
            </button>
            <DiscountSummary v={form}/>
          </div>
        </form>
      </section>

      {loading ? (
        <PageLoader/>
      ) : codes.length === 0 ? (
        <EmptyState title="No codes yet" message="Create your first discount code above."/>
      ) : (
        <section className="panel">
          <div className="panel-body flush">
            <div className="scroll-table">
              <table className="tbl">
                <thead>
                  <tr>
                    <th>Code</th>
                    <th>Off</th>
                    <th>Conditions</th>
                    <th>Status</th>
                    <th>Window</th>
                    <th className="r">Uses</th>
                    <th></th>
                  </tr>
                </thead>
                <tbody>
                  {codes.map(d => {
                    const st = _discountStatus(d);
                    const only = _discountEmails(d);
                    const stale = st.label === 'Expired' || st.label === 'Used up';
                    return (
                      <tr key={d.id}>
                        <td data-l="Code"><span style={{ font: 'var(--type-body-bold)', letterSpacing: '.04em' }}>{d.code}</span></td>
                        <td data-l="Off">
                          <span style={{ fontWeight: 600 }}>
                            {d.label || (d.kind === 'amount'
                              ? `BD ${Number(d.amount).toFixed(3)} off`
                              : `${d.percent}% off`)}
                          </span>
                        </td>
                        <td data-l="Conditions" style={{ fontSize: 12, color: 'var(--fg-2)' }}>
                          {Number(d.min_subtotal) > 0 && (
                            <div>Min spend BD {Number(d.min_subtotal).toFixed(3)}</div>
                          )}
                          {only.length > 0 ? (
                            <div title={only.join(', ')}>
                              {only.length} student{only.length === 1 ? '' : 's'} only
                              {(d.unknown_emails || []).length > 0 && (
                                <span style={{ color: 'var(--notati-amber)' }}>
                                  {' '}· {d.unknown_emails.length} not registered
                                </span>
                              )}
                            </div>
                          ) : null}
                          {!(Number(d.min_subtotal) > 0) && only.length === 0 && (
                            <span style={{ color: 'var(--fg-3)' }}>Anyone</span>
                          )}
                        </td>
                        <td data-l="Status">
                          <span style={{ display: 'inline-flex', alignItems: 'center', gap: 6, color: st.tone, fontWeight: 600, fontSize: 13 }}>
                            <span style={{ width: 7, height: 7, borderRadius: '50%', background: st.tone }}/>
                            {st.label}
                          </span>
                        </td>
                        <td data-l="Window" style={{ fontSize: 12, color: 'var(--fg-2)' }}>
                          {d.valid_from || d.valid_until
                            ? `${d.valid_from ? fmtDate(d.valid_from) : '-'} → ${d.valid_until ? fmtDate(d.valid_until) : '-'}`
                            : 'Always'}
                        </td>
                        <td className="r" data-l="Uses">
                          <span style={{ font: 'var(--type-body-bold)' }}>{d.uses_count}</span>
                          <span style={{ color: 'var(--fg-3)' }}>{d.max_uses != null ? ` / ${d.max_uses}` : ''}</span>
                        </td>
                        <td>
                          <div style={{ display: 'flex', gap: 6, justifyContent: 'flex-end', flexWrap: 'wrap' }}>
                            {stale && (
                              <button className="btn btn-primary btn-sm" disabled={busyId === d.id}
                                      title={st.label === 'Expired'
                                        ? 'Clear the end date and switch it back on'
                                        : 'Remove the uses cap and switch it back on'}
                                      onClick={() => reactivate(d)}>
                                Reactivate
                              </button>
                            )}
                            <button className="btn btn-soft btn-sm" disabled={busyId === d.id}
                                    onClick={() => setEditing(d)}>
                              <Icons.Edit size={13}/> Edit
                            </button>
                            <button className="btn btn-soft btn-sm" disabled={busyId === d.id}
                                    onClick={() => toggleActive(d)}>
                              {d.active ? 'Disable' : 'Enable'}
                            </button>
                            <button className="btn-icon" title="Delete" disabled={busyId === d.id}
                                    onClick={() => remove(d)}>
                              <Icons.Trash size={15}/>
                            </button>
                          </div>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </div>
        </section>
      )}

      <EditDiscountModal open={!!editing} discount={editing}
                         onClose={() => setEditing(null)} onSaved={replace}/>
    </div>
  );
}

/* ============================================================
   Campaigns — email offers, a personal code per student
   ============================================================ */
const _SEGMENT_LABEL = {
  previewed: 'Read a chapter',
  cold:      'Never opened',
  cancelled: 'Cancelled order',
};

/* A wa.me link for a Bahraini number as students type it: '3300 1111',
   '+973 3300 1111' or '0097333001111'. Null when there is no usable number. */
function _waLink(phone, text) {
  let d = String(phone || '').replace(/\D/g, '');
  if (d.startsWith('00')) d = d.slice(2);
  if (d.length === 8) d = '973' + d;
  if (d.length < 10) return null;
  return `https://wa.me/${d}?text=${encodeURIComponent(text)}`;
}

function _waMessage(r, c) {
  const first = (r.name || '').split(' ')[0] || 'there';
  return `Hi ${first}, it's Notati. I saw your order didn't go through. If you still want the notes, `
       + `here's ${c.percent}% off just for you: ${r.code} (valid until ${c.valid_until_text}). `
       + `Any questions, just reply here.`;
}

const _YEAR_LABEL = { 1: 'Year 1', 2: 'Year 2', 3: 'Year 3', 4: 'Year 4', unknown: 'Year unknown' };

/* Who a past campaign was narrowed to, in words: 'Year 2, Year 3 · College of Law'. */
function _filtersText(f) {
  if (!f) return '';
  const parts = [];
  if (f.years && f.years.length) parts.push(f.years.map(y => _YEAR_LABEL[y] || y).join(', '));
  if (f.colleges && f.colleges.length) parts.push(f.colleges.map(c => c || 'No college').join(', '));
  if (f.skip_previous) parts.push('new students only');
  return parts.join(' · ');
}

/* A toggle chip: one year or one college, with how many students it holds. */
function FilterChip({ on, label, n, onClick }) {
  return (
    <button type="button" onClick={onClick}
            className={`btn btn-sm ${on ? 'btn-primary' : 'btn-soft'}`}
            style={{ gap: 6 }}>
      {label}<span style={{ opacity: .7, fontWeight: 600 }}>{n}</span>
    </button>
  );
}

/* One ready-made campaign: the offer (changeable), who it reaches right now,
   the email as students will see it, and the Send button. The group is worked
   out by the server on every change, from the live data. */
function CampaignComposer({ kind, course, onSent, onClose }) {
  const { toast } = useToast();
  const [data,     setData]     = useStateAd(null);
  const [error,    setError]    = useStateAd('');
  const [loading,  setLoading]  = useStateAd(true);
  const [percent,  setPercent]  = useStateAd('');
  const [days,     setDays]     = useStateAd('');
  const [years,    setYears]    = useStateAd([]);
  const [colleges, setColleges] = useStateAd([]);
  const [skipPrev, setSkipPrev] = useStateAd(false);
  const [tab,      setTab]      = useStateAd(null);
  const [showAll,  setShowAll]  = useStateAd(false);
  const [busy,     setBusy]     = useStateAd(false);

  const opts = { percent, days, years, colleges, skip_previous: skipPrev, course };
  const optsKey = JSON.stringify(opts);

  useEffectAd(() => {
    let live = true;
    setLoading(true);
    // Typing '25' fires twice; wait for the pause.
    const t = setTimeout(() => {
      NotatiAPI.getCampaignPreview(kind, opts)
        .then(d => {
          if (!live) return;
          setData(d); setError('');
          if (percent === '') setPercent(String(d.percent));
          if (days === '') setDays(String(d.days));
        })
        .catch(e => live && setError(e.message || 'Could not load the campaign.'))
        .finally(() => live && setLoading(false));
    }, data ? 350 : 0);
    return () => { live = false; clearTimeout(t); };
  }, [kind, optsKey]);

  if (!data) {
    return error
      ? <section className="panel"><div className="panel-body"><p style={{ color: 'var(--notati-crimson)' }}>{error}</p></div></section>
      : <PageLoader rows={4}/>;
  }

  const isWinback = kind === 'winback';
  const isFinals = kind === 'finals' || kind === 'midterms';   // exam campaigns
  const whatsapp = isWinback ? data.counts.cancelled : 0;
  const emailCount = data.total - whatsapp;
  const previewKeys = Object.keys(data.previews);
  const shownTab = previewKeys.includes(tab) ? tab : previewKeys[0];
  const preview = shownTab ? data.previews[shownTab] : null;
  const facts = data.facts;
  const yearKeys = ['1', '2', '3', '4', 'unknown'].filter(k => facts.years[k]);
  const collegeKeys = Object.keys(facts.colleges).sort((a, b) => facts.colleges[b] - facts.colleges[a]);
  const toggle = (list, set, v) => set(list.includes(v) ? list.filter(x => x !== v) : [...list, v]);
  const segLabel = { previewed: 'Read a chapter', cold: 'Never opened', main: 'The email' };

  async function send() {
    if (!window.confirm(`Email ${emailCount} student${emailCount !== 1 ? 's' : ''} now, each with their own `
                        + `${data.percent}% code valid until ${data.valid_until_text}? This cannot be undone.`)) return;
    setBusy(true);
    try {
      const res = await NotatiAPI.sendCampaign(kind, {
        percent: Number(percent), days: Number(days),
        years: years.map(y => (y === 'unknown' ? y : Number(y))), colleges,
        skip_previous: skipPrev, course,
      });
      if (res.failed) toast.error(`${res.sent} sent, ${res.failed} failed`,
                                  'Open the campaign below to send the rest.');
      else toast.success('Campaign sent', `${res.sent} student${res.sent !== 1 ? 's' : ''} emailed.`);
      onSent && onSent();
    } catch (e) {
      toast.error('Could not send', e.message);
    } finally { setBusy(false); }
  }

  const label = { fontSize: 12, fontWeight: 600, color: 'var(--fg-2)', display: 'block', marginBottom: 6 };

  return (
    <section className="panel" style={{ marginTop: 16 }}>
      <div className="panel-head" style={{ flexWrap: 'wrap', gap: 12, justifyContent: 'space-between' }}>
        <div>
          <h3 style={{ margin: 0 }}>{data.title}{data.course_name ? ` · ${data.course_name}` : ''}</h3>
          <p style={{ margin: '4px 0 0', fontSize: 13, color: 'var(--fg-3)' }}>
            {data.who} A personal code each, for their account only, one use.
          </p>
        </div>
        <button className="btn btn-soft btn-sm" onClick={onClose}>Close</button>
      </div>
      <div className="panel-body">
        {/* The offer */}
        <div style={{ display: 'flex', gap: 16, flexWrap: 'wrap', alignItems: 'flex-end' }}>
          <div>
            <label style={label}>Discount</label>
            <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
              <input className="form-input" type="number" min="1" max="90" value={percent}
                     onChange={e => setPercent(e.target.value)} style={{ width: 84 }}/>
              <span style={{ color: 'var(--fg-3)' }}>% off</span>
            </div>
          </div>
          {isFinals ? (
            <div>
              <label style={label}>Valid until</label>
              <div style={{ padding: '9px 0', color: 'var(--fg-2)' }}>
                the end of the exam day · {data.valid_until_text}
              </div>
            </div>
          ) : (
            <div>
              <label style={label}>Valid for</label>
              <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                <input className="form-input" type="number" min="1" max="60" value={days}
                       onChange={e => setDays(e.target.value)} style={{ width: 84 }}/>
                <span style={{ color: 'var(--fg-3)' }}>days · until {data.valid_until_text}</span>
              </div>
            </div>
          )}
          {(String(data.default_percent) !== percent || (!isFinals && String(data.default_days) !== days)) && (
            <button className="btn btn-soft btn-sm"
                    onClick={() => { setPercent(String(data.default_percent)); setDays(String(data.default_days)); }}>
              {isFinals ? `Back to ${data.default_percent}%` : `Back to ${data.default_percent}% · ${data.default_days} days`}
            </button>
          )}
        </div>
        {error && <p style={{ color: 'var(--notati-crimson)', fontSize: 13, margin: '10px 0 0' }}>{error}</p>}

        {/* Who */}
        <UserPageSection title="Who" note={`${facts.all} student${facts.all !== 1 ? 's' : ''} match right now. Tap to narrow; nothing ticked means everyone.`}>
          {yearKeys.length > 0 && (
            <div className="filters" style={{ margin: '0 0 8px', flexWrap: 'wrap' }}>
              {yearKeys.map(k => (
                <FilterChip key={k} label={_YEAR_LABEL[k]} n={facts.years[k]}
                            on={years.includes(k)} onClick={() => toggle(years, setYears, k)}/>
              ))}
            </div>
          )}
          {collegeKeys.length > 1 && (
            <div className="filters" style={{ margin: '0 0 8px', flexWrap: 'wrap' }}>
              {collegeKeys.map(k => (
                <FilterChip key={k || '-'} label={k || 'No college'} n={facts.colleges[k]}
                            on={colleges.includes(k)} onClick={() => toggle(colleges, setColleges, k)}/>
              ))}
            </div>
          )}
          {facts.had_it_before > 0 && (
            <label style={{ display: 'flex', gap: 8, alignItems: 'center', fontSize: 13, color: 'var(--fg-2)', marginTop: 6 }}>
              <input type="checkbox" checked={skipPrev} onChange={e => setSkipPrev(e.target.checked)}/>
              Leave out the {facts.had_it_before} who already got this campaign before
            </label>
          )}
          <p style={{ fontSize: 12, color: 'var(--fg-3)', margin: '8px 0 0' }}>
            Year is read from the course codes they bought (or opened): 1XX is year 1, 2XX year 2, and so on.
          </p>
        </UserPageSection>

        <div style={{ display: 'flex', gap: 12, flexWrap: 'wrap', marginTop: 16, opacity: loading ? .55 : 1 }}>
          {isWinback ? (
            <>
              <UserPageStat label="Read a chapter" value={String(data.counts.previewed)}
                            color="var(--notati-walnut)" sub="email names the course they looked at"/>
              <UserPageStat label="Never opened" value={String(data.counts.cold)}
                            color="var(--notati-amber)" sub="email points to the free chapters"/>
              <UserPageStat label="Cancelled order" value={String(data.counts.cancelled)}
                            color="var(--notati-forest)" sub="not emailed: WhatsApp them yourself"/>
            </>
          ) : (
            <UserPageStat label="Will get it" value={String(data.total)} color="var(--notati-walnut)"
                          sub={data.total === facts.all ? 'everyone who matches' : `of ${facts.all} who match`}/>
          )}
        </div>
        {data.opted_out > 0 && (
          <p style={{ fontSize: 12, color: 'var(--fg-3)', margin: '10px 0 0' }}>
            {data.opted_out} student{data.opted_out !== 1 ? 's have' : ' has'} asked not to get offers and {data.opted_out !== 1 ? 'are' : 'is'} always left out.
          </p>
        )}

        {data.total === 0 ? (
          <div style={{ marginTop: 16 }}>
            <EmptyState title="Nobody matches right now"
                        message="No student fits this campaign with these choices. The group updates by itself as students sign up and buy."/>
          </div>
        ) : (
          <>
            <UserPageSection title="The email" note="exactly as a student will see it, with a sample code">
              {previewKeys.length > 1 && (
                <div className="filters" style={{ margin: '0 0 10px' }}>
                  {previewKeys.map(id => (
                    <button key={id} className={`btn btn-sm ${shownTab === id ? 'btn-primary' : 'btn-soft'}`}
                            onClick={() => setTab(id)}>{segLabel[id] || id}</button>
                  ))}
                </div>
              )}
              {preview ? (
                <div>
                  <div style={{ fontSize: 13, color: 'var(--fg-2)', marginBottom: 8 }}>
                    <strong>Subject:</strong> {preview.subject}
                    <span style={{ color: 'var(--fg-3)' }}> · to {preview.to}</span>
                  </div>
                  <iframe title="Email preview" srcDoc={preview.html} sandbox=""
                          style={{ width: '100%', height: 640, border: '1px solid var(--border-1)',
                                   borderRadius: 'var(--r-5)', background: '#FBF7F3' }}/>
                </div>
              ) : <p style={{ fontSize: 13, color: 'var(--fg-3)' }}>Nobody here is emailed.</p>}
            </UserPageSection>

            <UserPageSection title={`Who gets it (${data.total})`}>
              <button className="btn btn-soft btn-sm" onClick={() => setShowAll(v => !v)}>
                {showAll ? 'Hide the list' : `Show all ${data.total}`}
              </button>
              {showAll && (
                <div className="scroll-table" style={{ marginTop: 10 }}>
                  <table className="tbl">
                    <thead><tr><th>Name</th><th>Year</th><th>College</th><th>{isWinback ? 'Group' : 'Why'}</th><th>Course</th></tr></thead>
                    <tbody>
                      {data.audience.map(r => (
                        <tr key={r.id}>
                          <td data-l="Name">{r.name}<div style={{ fontSize: 12, color: 'var(--fg-3)' }}>{r.email}</div></td>
                          <td data-l="Year">{r.year ? `Year ${r.year}` : '—'}</td>
                          <td data-l="College" style={{ color: 'var(--fg-2)' }}>{r.college || '—'}</td>
                          <td data-l={isWinback ? 'Group' : 'Why'}>
                            {isWinback
                              ? <span className="tag tag-soft">{_SEGMENT_LABEL[r.segment]}</span>
                              : <span style={{ color: 'var(--fg-2)' }}>{_detailText(kind, r.detail) || '—'}</span>}
                          </td>
                          <td data-l="Course" style={{ color: 'var(--fg-2)' }}>{r.course || '—'}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </UserPageSection>

            <div style={{ display: 'flex', alignItems: 'center', gap: 12, flexWrap: 'wrap', marginTop: 22 }}>
              <button className="btn btn-primary" onClick={send} disabled={busy || loading || !!error || emailCount === 0}>
                <Icons.Mail size={16}/> {busy ? 'Sending…' : `Send to ${emailCount} student${emailCount !== 1 ? 's' : ''}`}
              </button>
              {whatsapp > 0 && (
                <span style={{ fontSize: 12, color: 'var(--fg-3)' }}>
                  The {whatsapp} with a cancelled order get a code too; you will find
                  their WhatsApp links in the campaign once it is sent.
                </span>
              )}
            </div>
          </>
        )}
      </div>
    </section>
  );
}

/* What 'detail' means for each campaign, as a phrase for the list. */
function _detailText(kind, detail) {
  if (!detail) return '';
  if (kind === 'finish') return `Owns ${detail} chapters`;
  if (kind === 'lapsed') return `Last bought in ${detail}`;
  return detail;
}

/* Exam campaigns (finals, midterms): complete the set. Every course with an
   exam in the current period, earliest first. Its email is due a few days
   before the exam; the admin presses Set up → Send. */
const _FINALS_STATE = {
  due:      { label: 'Due today',  bg: 'rgba(196, 140, 40, .16)', fg: 'var(--notati-amber)' },
  upcoming: { label: 'Upcoming',   bg: 'var(--bg-card-2)',       fg: 'var(--fg-3)' },
  sent:     { label: 'Sent',       bg: 'rgba(122,155,107,.18)',  fg: 'var(--notati-forest)' },
  over:     { label: 'Exam over',  bg: 'var(--bg-card-2)',       fg: 'var(--fg-3)' },
};

function _dayText(iso) {
  const d = new Date(iso + 'T12:00:00');
  return d.toLocaleDateString('en-GB', { weekday: 'short', day: 'numeric', month: 'short' });
}

function ExamPlanner({ kind, version, open, onPick, onClose }) {
  const { toast } = useToast();
  const [data, setData] = useStateAd(null);
  const [showAll, setShowAll] = useStateAd(false);
  useEffectAd(() => {
    setData(null);
    NotatiAPI.getExamSchedule(kind)
      .then(setData)
      .catch(e => toast.error('Could not load the exam plan', e.message));
  }, [kind, version]);
  if (!data) return <PageLoader rows={3}/>;

  const word = kind === 'midterms' ? 'midterm' : 'final';
  const title = kind === 'midterms' ? 'Midterms: complete the set' : 'Finals: complete the set';
  const p = data.period;
  if (!p) {
    return (
      <section className="panel" style={{ marginTop: 16 }}>
        <div className="panel-head" style={{ justifyContent: 'space-between' }}>
          <h3 style={{ margin: 0 }}>{title}</h3>
          <button className="btn btn-soft btn-sm" onClick={onClose}>Close</button>
        </div>
        <div className="panel-body">
          <EmptyState title={`No ${word} exam dates yet`}
                      message={`Send Claude the ${word} exam sheet when it comes out; this plan fills in from it, with the right students at that time.`}/>
        </div>
      </section>
    );
  }

  const rows = data.courses;
  const due = rows.filter(r => r.state === 'due' && r.partial > 0);
  const live = rows.filter(r => r.state !== 'over');
  const shown = showAll ? rows : live;

  return (
    <section className="panel" style={{ marginTop: 16 }}>
      <div className="panel-head" style={{ flexWrap: 'wrap', gap: 8, justifyContent: 'space-between' }}>
        <div>
          <h3 style={{ margin: 0 }}>{title}</h3>
          <p style={{ margin: '4px 0 0', fontSize: 13, color: 'var(--fg-3)' }}>
            {p.name}. Students who own part of a course get {p.percent}% off, {p.lead_days} days
            before that course's {word} exam. Each code works until the end of the exam day.
          </p>
        </div>
        <button className="btn btn-soft btn-sm" onClick={onClose}>Close</button>
      </div>
      <div className="panel-body">
        <p style={{ margin: '0 0 12px', fontSize: 14, fontWeight: 600,
                    color: due.length ? 'var(--notati-amber)' : 'var(--fg-3)' }}>
          {due.length
            ? `${due.length} course${due.length !== 1 ? 's are' : ' is'} due today: `
              + due.map(r => r.course).join(', ')
            : 'Nothing due today.'}
        </p>
        <div className="scroll-table">
          <table className="tbl">
            <thead><tr><th>Course</th><th>Exam</th><th>Send on</th><th>Own part</th><th>Status</th><th></th></tr></thead>
            <tbody>
              {shown.map(r => {
                const st = _FINALS_STATE[r.state];
                const exam = r.first_exam === r.last_exam
                  ? _dayText(r.first_exam) : `${_dayText(r.first_exam)} & ${_dayText(r.last_exam)}`;
                const canSend = r.state !== 'over' && r.partial > 0;
                return (
                  <tr key={r.course_id} style={open === r.course_id ? { background: 'var(--bg-section)' } : null}>
                    <td data-l="Course"><strong>{r.course}</strong></td>
                    <td data-l="Exam">{exam}</td>
                    <td data-l="Send on">{_dayText(r.send_on)}</td>
                    <td data-l="Own part">{r.partial || '—'}</td>
                    <td data-l="Status">
                      <span className="tag" style={{ background: st.bg, color: st.fg }}>
                        {st.label}{r.state === 'sent' && r.campaign ? ` · ${r.campaign.stats.emailed} emailed` : ''}
                      </span>
                      {r.state === 'sent' && r.campaign && r.campaign.stats.buyers > 0 && (
                        <span style={{ marginLeft: 8, fontSize: 12, color: 'var(--notati-forest)' }}>
                          {r.campaign.stats.buyers} bought
                        </span>
                      )}
                    </td>
                    <td data-l="">
                      {canSend && (
                        <button className={`btn btn-sm ${r.state === 'due' ? 'btn-primary' : 'btn-soft'}`}
                                onClick={() => onPick(r.course_id)}>
                          {open === r.course_id ? 'Close' : r.state === 'sent' ? 'Send to new ones' : 'Set up'}
                        </button>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
        {rows.length > live.length && (
          <button className="btn btn-soft btn-sm" style={{ marginTop: 10 }} onClick={() => setShowAll(v => !v)}>
            {showAll ? 'Hide finished exams' : `Show ${rows.length - live.length} finished exam${rows.length - live.length !== 1 ? 's' : ''}`}
          </button>
        )}
      </div>
    </section>
  );
}

/* The library: every ready-made campaign with how many it reaches today. */
function CampaignLibrary({ version, active, onPick }) {
  const { toast } = useToast();
  const [rows, setRows] = useStateAd(null);
  useEffectAd(() => {
    NotatiAPI.getCampaignTemplates()
      .then(setRows)
      .catch(e => toast.error('Could not load campaigns', e.message));
  }, [version]);
  if (!rows) return <PageLoader rows={2}/>;
  return (
    <div style={{ display: 'grid', gap: 12, gridTemplateColumns: 'repeat(auto-fill, minmax(240px, 1fr))' }}>
      {rows.map(t => (
        <button key={t.kind} type="button" onClick={() => onPick(t.kind, t.planner)}
                style={{ textAlign: 'left', cursor: 'pointer', font: 'inherit', color: 'var(--fg-1)',
                         background: active === t.kind ? 'var(--bg-card-2)' : 'var(--bg-card)',
                         border: `1px solid ${active === t.kind ? 'var(--notati-walnut)' : 'var(--border-1)'}`,
                         borderRadius: 'var(--r-5)', padding: '16px 18px', display: 'flex',
                         flexDirection: 'column', gap: 6 }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'baseline', gap: 8 }}>
            <strong style={{ fontSize: 15, color: 'var(--fg-1)' }}>{t.title}</strong>
            <span style={{ fontSize: 22, fontWeight: 800, color: t.count ? 'var(--notati-walnut)' : 'var(--fg-3)' }}>{t.count}</span>
          </div>
          <span style={{ fontSize: 13, color: 'var(--fg-3)', lineHeight: 1.5, flex: 1 }}>{t.who}</span>
          <span style={{ fontSize: 12, color: 'var(--fg-2)', fontWeight: 600 }}>
            {t.planner
              ? `${t.percent}% off · ${t.days} days before each exam · ${active === t.kind ? 'open below' : 'Open →'}`
              : `${t.percent}% off · ${t.days} days · ${active === t.kind ? 'open below' : 'Set up →'}`}
          </span>
        </button>
      ))}
    </div>
  );
}

function CampaignCard({ campaign, onChange }) {
  const { toast } = useToast();
  const [open, setOpen] = useStateAd(false);
  const [busy, setBusy] = useStateAd(false);
  const c = campaign, st = c.stats;
  const leads = c.recipients.filter(r => r.segment === 'cancelled');

  async function sendRest() {
    setBusy(true);
    try {
      const res = await NotatiAPI.sendCampaignRest(c.id);
      if (res.failed) toast.error(`${res.sent} sent, ${res.failed} still failing`, 'Try again in a minute.');
      else toast.success('Sent', `${res.sent} more student${res.sent !== 1 ? 's' : ''} emailed.`);
      onChange && onChange();
    } catch (e) { toast.error('Could not send', e.message); }
    finally { setBusy(false); }
  }

  const status = r => r.segment === 'cancelled' ? 'WhatsApp'
                    : r.opted_out ? 'Unsubscribed'
                    : r.emailed_at ? 'Emailed'
                    : r.email_error ? 'Not sent' : 'Waiting';

  return (
    <section className="panel" style={{ marginTop: 16 }}>
      <div className="panel-head" style={{ flexWrap: 'wrap', gap: 8 }}>
        <div>
          <h3 style={{ margin: 0 }}>{c.title || 'Campaign'}{c.course_name ? ` · ${c.course_name}` : ''} · sent {fmtDate(c.created_at)}</h3>
          <p style={{ margin: '4px 0 0', fontSize: 13, color: 'var(--fg-3)' }}>
            {c.percent}% off · codes valid until {c.valid_until_text}
            {_filtersText(c.filters) && <> · {_filtersText(c.filters)}</>}
          </p>
        </div>
      </div>
      <div className="panel-body">
        <div style={{ display: 'flex', gap: 12, flexWrap: 'wrap' }}>
          <UserPageStat label="Emailed" value={String(st.emailed)}
                        sub={st.not_emailed ? `${st.not_emailed} not reached yet` : `of ${st.recipients - st.whatsapp} by email`}/>
          <UserPageStat label="Bought" value={String(st.buyers)} color="var(--notati-forest)"
                        sub={st.orders_pending ? `${st.orders_pending} order${st.orders_pending !== 1 ? 's' : ''} waiting for payment` : 'with their code'}/>
          <UserPageStat label="Revenue" value={`BD ${st.revenue}`} color="var(--notati-walnut)"
                        sub="paid orders, after the discount"/>
          <UserPageStat label="Unsubscribed" value={String(st.unsubscribed)} sub="asked for no more offers"/>
        </div>

        {st.not_emailed > 0 && (
          <div style={{ marginTop: 14, padding: '10px 14px', borderRadius: 'var(--r-4)',
                        background: 'rgba(176, 58, 58, .08)', display: 'flex', alignItems: 'center',
                        gap: 12, flexWrap: 'wrap', fontSize: 13 }}>
            <span style={{ color: 'var(--notati-crimson)', fontWeight: 600 }}>
              {st.not_emailed} email{st.not_emailed !== 1 ? 's' : ''} did not go out.
            </span>
            <button className="btn btn-soft btn-sm" onClick={sendRest} disabled={busy}>
              {busy ? 'Sending…' : `Send to the ${st.not_emailed} not reached`}
            </button>
            <span style={{ color: 'var(--fg-3)' }}>Nobody already emailed is mailed again.</span>
          </div>
        )}

        {leads.length > 0 && (
          <UserPageSection title="Message these on WhatsApp" note="their order was cancelled: they were close to buying">
            <div className="scroll-table">
              <table className="tbl">
                <thead><tr><th>Name</th><th>Phone</th><th>Their code</th><th></th></tr></thead>
                <tbody>
                  {leads.map(r => {
                    const link = _waLink(r.phone, _waMessage(r, c));
                    return (
                      <tr key={r.id}>
                        <td data-l="Name">{r.name}{r.used && <span className="tag" style={{ marginLeft: 8, background: 'rgba(122,155,107,.18)', color: 'var(--notati-forest)' }}>Used</span>}</td>
                        <td data-l="Phone" style={{ color: 'var(--fg-2)' }}>{r.phone || '—'}</td>
                        <td data-l="Code"><code>{r.code}</code></td>
                        <td data-l="">
                          {link ? (
                            <a className="btn btn-primary btn-sm" href={link} target="_blank" rel="noopener">
                              Open WhatsApp
                            </a>
                          ) : <span style={{ fontSize: 12, color: 'var(--fg-3)' }}>No phone: email {r.email}</span>}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </UserPageSection>
        )}

        <UserPageSection title={`Everyone in it (${c.recipients.length})`}>
          <button className="btn btn-soft btn-sm" onClick={() => setOpen(v => !v)}>
            {open ? 'Hide the list' : 'Show the list'}
          </button>
          {open && (
            <div className="scroll-table" style={{ marginTop: 10 }}>
              <table className="tbl">
                <thead><tr><th>Name</th><th>Group</th><th>Code</th><th>Status</th><th>Used</th></tr></thead>
                <tbody>
                  {c.recipients.map(r => (
                    <tr key={r.id}>
                      <td data-l="Name">{r.name}<div style={{ fontSize: 12, color: 'var(--fg-3)' }}>{r.email}</div></td>
                      <td data-l="Group">{r.segment === 'main'
                        ? <span style={{ color: 'var(--fg-2)' }}>{_detailText(c.kind, r.detail) || r.course || '—'}</span>
                        : <span className="tag tag-soft">{_SEGMENT_LABEL[r.segment]}</span>}</td>
                      <td data-l="Code"><code>{r.code}</code></td>
                      <td data-l="Status" title={r.email_error || ''}
                          style={{ color: status(r) === 'Not sent' ? 'var(--notati-crimson)' : 'var(--fg-2)' }}>
                        {status(r)}
                      </td>
                      <td data-l="Used">{r.used ? '✓' : ''}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </UserPageSection>
      </div>
    </section>
  );
}

function CampaignsManager() {
  const { toast } = useToast();
  const [campaigns, setCampaigns] = useStateAd([]);
  const [loading,   setLoading]   = useStateAd(true);
  const [version,   setVersion]   = useStateAd(0);

  useEffectAd(() => {
    setLoading(true);
    NotatiAPI.getCampaigns()
      .then(setCampaigns)
      .catch(e => toast.error('Could not load campaigns', e.message))
      .finally(() => setLoading(false));
  }, [version]);
  const [active,    setActive]    = useStateAd(null);
  const [planner,   setPlanner]   = useStateAd(null);   // 'finals' | 'midterms' plan open
  const [examFor,   setExamFor]   = useStateAd(null);   // course id of the open exam composer
  const refresh = () => setVersion(v => v + 1);
  const pick = (kind, isPlanner) => {
    setExamFor(null);
    if (isPlanner) { setActive(null); setPlanner(p => (p === kind ? null : kind)); }
    else { setPlanner(null); setActive(a => (a === kind ? null : kind)); }
  };

  return (
    <div>
      <div className="page-head">
        <div className="ttl">
          <h1>Campaigns</h1>
          <p className="sub">Ready-made offers by email, each student with a code of their own. Every group is worked out from today's data, so the numbers change as students sign up and buy.</p>
        </div>
      </div>
      <CampaignLibrary version={version} active={active || planner} onPick={pick}/>
      {planner && (
        <ExamPlanner kind={planner} version={version} open={examFor}
                     onClose={() => { setPlanner(null); setExamFor(null); }}
                     onPick={id => setExamFor(f => (f === id ? null : id))}/>
      )}
      {planner && examFor && (
        <CampaignComposer key={`${planner}-${examFor}-${version}`} kind={planner} course={examFor}
                          onClose={() => setExamFor(null)}
                          onSent={() => { setExamFor(null); refresh(); }}/>
      )}
      {active && (
        <CampaignComposer key={`${active}-${version}`} kind={active}
                          onClose={() => setActive(null)}
                          onSent={() => { setActive(null); refresh(); }}/>
      )}
      {!loading && campaigns.length > 0 && (
        <h2 style={{ margin: '32px 0 0', font: 'var(--type-h3)' }}>Sent campaigns</h2>
      )}
      {loading ? <PageLoader rows={2}/> : campaigns.map(c => (
        <CampaignCard key={c.id} campaign={c} onChange={refresh}/>
      ))}
    </div>
  );
}

Object.assign(window, { AdminDashboard, ContentInbox, UploadNoteModal, NotesManager, UsersList, OrdersManager, DiscountsManager, AccessManager, TestimonialsManager, ChapterInsights, CampaignsManager });
