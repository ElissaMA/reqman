/**
 * 统一详情查看模块（工卡 / 工卡组 / 飞机）。
 *
 * 背景（2026-12 改造）：
 *   详情渲染原先是每个清单页各写一份，日志页又复制了三份（工卡/工卡组/飞机），
 *   每次调整详情字段都要同步 7 处，日志页经常与清单页不一致。
 *   现改为：只在这里渲染一次，所有页面（含日志页）通过 ReqManDetail.open() 复用。
 *
 * 数据来源：按 ID 请求后端接口（不再把整表 JSON 内嵌进页面）。
 *   - 工卡   /card/<id>            （作废卡同一接口，靠 d.cancelled 区分）
 *   - 工卡组 /card/sets/<id>
 *   - 飞机   /card/aircraft/<id>
 *
 * 弹窗骨架在 base.html（唯一一份），本模块只负责填内容与绑定底部按钮。
 */
(function () {
    'use strict';

    var ENDPOINTS = {
        card: function (id) { return '/card/' + id; },
        set: function (id) { return '/card/sets/' + id; },
        aircraft: function (id) { return '/card/aircraft/' + id; }
    };

    var TITLES = {
        card: '工卡详情',
        set: '工卡组详情',
        aircraft: '飞机详情'
    };

    // 各类型的默认动作；页面可用 register() 覆盖（如作废页改为内联编辑弹窗）
    var actions = {
        card: {
            edit: function (d) { window.ListUI.openEditor('/card/' + d.id + '/edit'); },
            deleteUrl: function (d) { return '/card/' + d.id + '/delete'; },
            deleteConfirm: function (d, t) {
                return '确认删除' + t + (d.task_code ? ' ' + d.task_code : '') + '？';
            }
        },
        set: {
            edit: function (d) { window.ListUI.openEditor('/card/sets/' + d.id + '/edit'); },
            deleteUrl: function (d) { return '/card/sets/' + d.id + '/delete'; },
            deleteConfirm: function (d, t) {
                return '确认删除' + t + (d.name ? ' ' + d.name : '') + '？关联工卡将解除绑定。';
            }
        },
        aircraft: {
            edit: function (d) { window.ListUI.openEditor('/card/aircraft/' + d.id + '/edit'); },
            deleteUrl: function (d) { return '/card/aircraft/' + d.id + '/delete'; },
            deleteConfirm: function (d, t) {
                return '确认删除' + t + (d.reg ? ' ' + d.reg : '') + '？';
            }
        }
    };

    function byId(id) { return document.getElementById(id); }

    function badge(ok, okText, badText) {
        return ok
            ? '<span class="badge bg-success">' + (okText || '已确认') + '</span>'
            : '<span class="badge bg-warning">' + (badText || '未确认') + '</span>';
    }

    function confirmBanner(ok, label) {
        return '<div class="d-flex justify-content-between align-items-center p-2 rounded mb-3 '
            + (ok ? 'bg-success-subtle' : 'bg-danger-subtle') + '">'
            + '<span class="small"><strong>' + label + '</strong> '
            + (ok ? '<span class="badge bg-success">已确认</span>'
                  : '<span class="badge bg-danger">未确认</span>')
            + '</span></div>';
    }

    function field(label, value, strong) {
        var body = value ? escapeHtml(value) : '—';
        return '<div class="mb-3"><label class="form-label small">' + label + '</label><div>'
            + (strong ? '<strong>' + body + '</strong>' : body) + '</div></div>';
    }

    /** 工具/航材清单表：两类的列结构一致，仅表头名与名称字段不同。 */
    function itemsBlock(title, items, nameKey, emptyText, confirmed) {
        var h = '<div class="mb-3"><label class="form-label small fw-bold">' + title + '</label>';
        if (items && items.length) {
            h += '<table class="table table-bordered table-sm mb-2"><thead><tr>'
                + '<th>' + (nameKey === 'device_name' ? '设备名称' : '航材名称') + '</th>'
                + '<th>件号</th><th>数量</th><th>备注</th><th>使用类型</th>'
                + '</tr></thead><tbody>';
            items.forEach(function (it) {
                h += '<tr><td>' + (escapeHtml(it[nameKey]) || '') + '</td>'
                    + '<td>' + (escapeHtml(it.part_number) || '') + '</td>'
                    + '<td>' + (escapeHtml(it.quantity) || '') + '</td>'
                    + '<td>' + (escapeHtml(it.remark) || '') + '</td>'
                    + '<td>' + (escapeHtml(it.usage_type) || '') + '</td></tr>';
            });
            h += '</tbody></table>';
        } else {
            h += '<p class="text-muted small mb-2">' + emptyText + '</p>';
        }
        h += '<span class="small text-muted">确认状态：' + badge(confirmed) + '</span></div>';
        return h;
    }

    /** 参考手册表：类型显示名走 reqmanManualLabel（与下拉同一来源）。 */
    function manualsBlock(title, manuals) {
        var h = '<div class="mb-3"><label class="form-label small fw-bold">' + title + '</label>';
        if (manuals && manuals.length) {
            h += '<table class="table table-bordered table-sm mb-2"><thead><tr>'
                + '<th style="width:14%">类型</th><th style="width:44%">章节号</th>'
                + '<th style="width:42%">标题</th></tr></thead><tbody>';
            manuals.forEach(function (m) {
                h += '<tr><td>' + (escapeHtml(reqmanManualLabel(m.type)) || '—') + '</td>'
                    + '<td class="text-break small font-monospace">' + (escapeHtml(m.chapter) || '—') + '</td>'
                    + '<td class="text-break small">' + (escapeHtml(m.label) || '—') + '</td></tr>';
            });
            h += '</tbody></table>';
        } else {
            h += '<p class="text-muted small mb-2">' + title + '：无</p>';
        }
        h += '</div>';
        return h;
    }

    function renderCard(d) {
        var h = confirmBanner(d.card_ok, '工卡数据已确认');

        // 作废卡额外展示作废信息，位置靠前，避免与正常卡混淆
        if (d.cancelled) {
            h += '<div class="mb-3 p-2 rounded bg-danger-subtle">'
                + '<label class="form-label small fw-bold mb-1">作废信息</label>'
                + '<div class="small">作废日期：' + (escapeHtml(d.cancelled_at) || '—') + '</div>'
                + (d.cancel_source ? '<div class="small text-muted">来源：' + escapeHtml(d.cancel_source) + '</div>' : '')
                + '</div>';
        }

        h += '<div class="row g-3 mb-3">'
            + '<div class="col-md-3"><label class="form-label small">工卡号</label><div><strong>'
            + (escapeHtml(d.task_code) || '—') + '</strong></div></div>'
            + '<div class="col-md-5"><label class="form-label small">工卡描述</label><div>'
            + (escapeHtml(d.task_name) || '—') + '</div></div>'
            + '<div class="col-md-2"><label class="form-label small">专业</label><div>'
            + (escapeHtml(d.category) || '—') + '</div></div>'
            + '<div class="col-md-2"><label class="form-label small">类型</label><div>'
            + (escapeHtml(d.task_type) || '—') + '</div></div>'
            + '</div>';

        h += field('所属工卡组', d.set_name);
        h += '<div class="mb-3"><label class="form-label small">编写日期</label><div>'
            + ((escapeHtml(d.write_date) || '').slice(0, 10) || '—') + '</div></div>';
        // 改版原因 / 修订内容：由 AMRO 工卡版本检查同步（只读展示；空值显示 —）
        h += '<div class="mb-3"><label class="form-label small">改版原因</label>'
            + '<div style="white-space:pre-wrap">' + (escapeHtml(d.revision_reason) || '—') + '</div></div>';
        h += '<div class="mb-3"><label class="form-label small">修订内容</label>'
            + '<div style="white-space:pre-wrap">' + (escapeHtml(d.revision_content) || '—') + '</div></div>';

        h += '<div class="mb-3"><label class="form-label small fw-bold">&#x1F514; 提醒类型</label><div>'
            + (escapeHtml(d.reminder_type) || '无') + '</div>'
            + '<span class="small text-muted">确认状态：' + badge(d.reminder_confirmed) + '</span></div>';

        h += itemsBlock('&#x1F527; 工具清单', d.tools, 'device_name', '工具清单：无', d.tools_confirmed);
        h += itemsBlock('&#x1F4E6; 航材清单', d.materials, 'material_name', '航材清单：无', d.materials_confirmed);
        h += manualsBlock('&#x1F4D6; 参考手册', d.manuals);
        h += '<div class="mb-0"><label class="form-label small fw-bold">备注</label>'
            + '<div class="text-muted">' + (escapeHtml(d.remark) || '—') + '</div></div>';
        return h;
    }

    function renderSet(d) {
        var h = confirmBanner(d.card_ok, '工卡组数据已确认');
        h += '<div class="row g-3 mb-3">'
            + '<div class="col-md-6"><label class="form-label small">名称</label><div><strong>'
            + (escapeHtml(d.name) || '—') + '</strong></div></div>'
            + '<div class="col-md-6"><label class="form-label small">专业</label><div>'
            + (escapeHtml(d.category) || '—') + '</div></div>'
            + '</div>';

        h += '<div class="mb-3"><label class="form-label small fw-bold">&#x1F514; 提醒类型</label><div>'
            + (escapeHtml(d.reminder_type) || '无') + '</div>'
            + '<span class="small text-muted">确认状态：' + badge(d.reminder_confirmed) + '</span></div>';

        if (d.cards && d.cards.length) {
            h += '<label class="form-label small fw-bold">组内工卡(' + d.cards.length + ')</label>'
                + '<table class="table table-bordered table-sm mb-3"><thead><tr>'
                + '<th>工卡号</th><th>工卡名称</th></tr></thead><tbody>';
            d.cards.forEach(function (c) {
                h += '<tr><td><code>' + (escapeHtml(c.task_code) || '') + '</code></td>'
                    + '<td>' + (escapeHtml(c.task_name) || '') + '</td></tr>';
            });
            h += '</tbody></table>';
        }

        h += itemsBlock('&#x1F527; 共用工具清单', d.tools, 'device_name', '共用工具清单：无', d.tools_confirmed);
        h += itemsBlock('&#x1F4E6; 共用航材清单', d.materials, 'material_name', '共用航材清单：无', d.materials_confirmed);
        h += manualsBlock('&#x1F4D6; 共用参考手册', d.manuals);
        h += '<div class="mb-0"><label class="form-label small fw-bold">说明</label>'
            + '<div class="text-muted">' + (escapeHtml(d.description) || '—') + '</div></div>';
        return h;
    }

    function renderAircraft(d) {
        var rows = [
            ['飞机号', d.reg], ['机型', d.model], ['发动机', d.engine],
            ['FSN', d.fsn], ['MSN', d.msn], ['APU', d.apu]
        ];
        var h = '<table class="table table-bordered table-sm mb-0"><tbody>';
        rows.forEach(function (r) {
            h += '<tr><th style="width:120px">' + r[0] + '</th><td>'
                + (escapeHtml(r[1]) || '—') + '</td></tr>';
        });
        h += '</tbody></table>';
        return h;
    }

    var RENDERERS = { card: renderCard, set: renderSet, aircraft: renderAircraft };

    // 请求超时：服务端挂起时不能让弹窗永久停在「加载中」
    var REQUEST_TIMEOUT_MS = 10000;
    // 请求序号：快速连点两条记录时只认最后一次，避免慢的旧响应覆盖新内容
    var reqSeq = 0;

    function showNotice(html) {
        byId('detailContent').innerHTML = html;
        toggleFooterActions(false);
        showModal();
    }

    /** 记录已删除：只留提示与关闭，不留编辑/删除（避免对不存在的记录操作）。 */
    function showMissing(options) {
        showNotice('<div class="alert alert-secondary mb-0">该记录已删除'
            + ((options && options.missingNote) || '') + '</div>');
    }

    /** 加载失败（超时/网络/服务端）：与「记录已删除」区分，否则会误导排查方向。 */
    function showLoadError(message) {
        showNotice('<div class="alert alert-warning mb-0">' + escapeHtml(message) + '</div>');
    }

    function toggleFooterActions(enabled) {
        ['detailEditBtn', 'detailDeleteBtn'].forEach(function (id) {
            var el = byId(id);
            if (el) el.classList.toggle('d-none', !enabled);
        });
        if (!enabled) byId('detailRestoreBtn').classList.add('d-none');
    }

    function showModal() {
        var modalEl = byId('detailModal');
        var inst = window.bootstrap.Modal.getOrCreateInstance(modalEl);
        inst.show();
    }

    function hideModal() {
        var inst = window.bootstrap.Modal.getInstance(byId('detailModal'));
        if (inst) inst.hide();
    }

    function wireFooter(type, d) {
        var acts = actions[type] || {};
        var typeLabel = TITLES[type].replace('详情', '');
        var isCancelled = (type === 'card' && !!d.cancelled);
        // 页面是否自带作废语义（作废页注册了 restore）。日志页等未注册，
        // 此时不能套用普通工卡动作：/card/<id>/edit 对作废卡会直接跳回清单。
        var pageHandlesCancelled = typeof acts.restore === 'function';

        var editBtn = byId('detailEditBtn');
        editBtn.classList.remove('d-none');
        if (isCancelled && !pageHandlesCancelled) {
            editBtn.textContent = '去作废页编辑';
            editBtn.title = '作废工卡需在「作废工卡」页编辑';
            editBtn.onclick = function () { window.location.href = '/card/cancelled'; };
        } else {
            editBtn.textContent = '编辑';
            editBtn.title = '';
            editBtn.onclick = function () { acts.edit(d); };
        }

        // 恢复：仅作废工卡且页面注册了恢复动作时出现，放在右侧常用操作区
        var restoreBtn = byId('detailRestoreBtn');
        if (isCancelled && pageHandlesCancelled) {
            restoreBtn.classList.remove('d-none');
            restoreBtn.onclick = function () { acts.restore(d); };
        } else {
            restoreBtn.classList.add('d-none');
        }

        // 删除：独占左下角，点击先关弹窗再删除
        var delBtn = byId('detailDeleteBtn');
        delBtn.classList.remove('d-none');
        if (isCancelled && !pageHandlesCancelled) {
            // 未注册作废语义的页面上，按「彻底删除」处理并给出不可恢复提示
            delBtn.setAttribute('data-url', '/card/cancelled/' + d.id + '/delete');
            delBtn.setAttribute('data-confirm',
                '确认彻底删除作废工卡 ' + (d.task_code || '') + '？删除后不可恢复。');
        } else {
            delBtn.setAttribute('data-url', acts.deleteUrl(d));
            delBtn.setAttribute('data-confirm', acts.deleteConfirm(d, typeLabel));
        }
        delBtn.setAttribute('data-id', d.id);
        delBtn.onclick = function () {
            // 先隐藏详情，避免删除后仍停留在已删记录上；确认框在 DOM 中更靠后，不会被遮住
            var self = this;
            hideModal();
            window.ListUI.delFrom(self);
        };
    }

    /**
     * 打开某条记录的详情。
     * @param {string} type  card | set | aircraft
     * @param {number} id    记录 ID
     * @param {object} [options] { missingNote: 记录不存在时附加的 HTML 片段 }
     */
    function open(type, id, options) {
        if (!ENDPOINTS[type]) {
            window.showToast('不支持的详情类型：' + type, 'error');
            return;
        }
        var myReq = ++reqSeq;
        byId('detailModalTitle').textContent = TITLES[type];
        showNotice('<p class="text-muted mb-0">加载中…</p>');

        var controller = (typeof window.AbortController === 'function')
            ? new window.AbortController() : null;
        var timer = null;
        // 超时用 Promise.race 兜底，而不是只依赖 abort()：
        // 只 abort 的话，若请求被上层包装（或环境不支持 reject），界面会一直停在「加载中」。
        var timeoutPromise = new Promise(function (_resolve, reject) {
            timer = window.setTimeout(function () {
                if (controller) controller.abort();
                var e = new Error('timeout');
                e.name = 'AbortError';
                reject(e);
            }, REQUEST_TIMEOUT_MS);
        });

        function cleanup() {
            if (timer) window.clearTimeout(timer);
        }

        var request = fetch(ENDPOINTS[type](id), {
            headers: { 'X-Requested-With': 'XMLHttpRequest' },
            signal: controller ? controller.signal : undefined
        })
            .then(function (r) {
                if (r.ok) return r.json();
                var httpErr = new Error('HTTP ' + r.status);
                httpErr.status = r.status;
                throw httpErr;
            });

        Promise.race([request, timeoutPromise])
            .then(function (res) {
                cleanup();
                if (myReq !== reqSeq) return;   // 已有更新的请求，丢弃过期响应
                if (!res || res.success === false) {
                    var bad = new Error('invalid payload');
                    bad.status = 404;
                    throw bad;
                }
                var d = res.data || res;
                if (type === 'card' && d.cancelled) {
                    byId('detailModalTitle').textContent = '作废工卡详情';
                }
                byId('detailContent').innerHTML = RENDERERS[type](d);
                toggleFooterActions(true);
                wireFooter(type, d);
                showModal();
            })
            .catch(function (err) {
                cleanup();
                if (myReq !== reqSeq) return;
                if (err && err.name === 'AbortError') {
                    showLoadError('加载超时，请稍后重试');
                    return;
                }
                if (err && err.status === 404) {
                    showMissing(options);
                    return;
                }
                showLoadError('加载失败，请稍后重试');
            });
    }

    /** 覆盖某类型的默认动作（作废页用它接管编辑/恢复）。 */
    function register(type, overrides) {
        if (!actions[type]) actions[type] = {};
        Object.keys(overrides || {}).forEach(function (k) { actions[type][k] = overrides[k]; });
    }

    window.ReqManDetail = { open: open, register: register };
}());
