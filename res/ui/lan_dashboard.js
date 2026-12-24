(function () {
    'use strict';

    /* ================= 常量与状态 ================= */

    var DISCOVER_INTERVAL_MS = 2000;
    var FALLBACK_POLL_MS = 5000;
    var PAIR_POLL_MS = 1000;
    var LOGS_POLL_MS = 1000;
    var FETCH_TIMEOUT_MS = 3500;
    var FRAME_TIMEOUT_MS = 8000;
    var STREAM_STALE_MS = 25000;     // 服务端 10s 发一次心跳
    var STREAM_RETRY_MIN = 1000;
    var STREAM_RETRY_MAX = 8000;
    var RECENT_ERROR_MS = 600000;    // 10 分钟内 ERROR 参与标红
    var MAX_LOG_LINES = 400;
    var INLINE_W = 360;
    var INLINE_Q = 62;
    var FOCUS_W = 880;
    var FOCUS_Q = 70;
    var LIVE_W = 560;
    var LIVE_Q = 68;
    var LIVE_FPS = 15;
    var LIVE_FPS_OPTIONS = [5, 10, 15, 20];

    var S = {
        instances: new Map(),          // instance_id -> view
        frames: new Map(),             // winKey -> {key, instId, roleId, hwnd, label, url, updatedAt, error, ...}
        cards: new Map(),              // winKey -> {key, instId, device, els, chromeSig}
        deviceEls: new Map(),
        instanceEls: new Map(),
        hiddenOffline: new Set(),
        collapsedDevices: new Set(),
        filter: 'all',
        query: '',
        layoutSig: '',
        renderQueued: false,
        originOk: true,
        lastDiscoverAt: 0,
        updatedAt: 0,
        liveFps: LIVE_FPS,
        hoverLive: true,
        hoverKey: '',
        staticQueue: [],
        staticActive: 0,
        staticActiveInst: new Set(),
        observer: null,
        discoverTimer: null,
        tickRunning: false,
        logs: null,
        focus: null,
        toastTimer: null,
        searchDebounce: null
    };

    var elLayout = document.getElementById('layout');
    var elEmpty = document.getElementById('empty');
    var elAlertBar = document.getElementById('alert-bar');
    var elAlertInner = document.getElementById('alert-inner');
    var elLivePill = document.getElementById('live-pill');
    var elLiveText = document.getElementById('live-text');
    var elBrandSub = document.getElementById('brand-sub');
    var elVisibleCount = document.getElementById('visible-count');
    var elPreviewState = document.getElementById('preview-state');
    var elLastEvent = document.getElementById('last-event');
    var elSearch = document.getElementById('search-input');
    var elHoverLive = document.getElementById('btn-hover-live');
    var elHoverLiveText = document.getElementById('hover-live-text');
    var elLiveFps = document.getElementById('live-fps');
    var elFilterChips = document.getElementById('filter-chips');
    var elToast = document.getElementById('toast');

    var elFocusModal = document.getElementById('focus-modal');
    var elFocusTitle = document.getElementById('focus-title');
    var elFocusSub = document.getElementById('focus-sub');
    var elFocusImg = document.getElementById('focus-img');
    var elFocusOverlay = document.getElementById('focus-overlay');
    var elFocusChips = document.getElementById('focus-chips');
    var elFocusActions = document.getElementById('focus-actions');
    var elFocusProgress = document.getElementById('focus-progress');
    var elFocusCanvas = document.getElementById('focus-canvas');
    var elFocusFps = document.getElementById('focus-fps');
    var elFocusScheme = document.getElementById('focus-scheme-slot');

    var elLogsModal = document.getElementById('logs-modal');
    var elLogsBox = document.getElementById('logs-box');
    var elLogsTitle = document.getElementById('logs-title');
    var elLogsSub = document.getElementById('logs-sub');
    var elLogsCount = document.getElementById('logs-count');

    /* ================= 基础工具 ================= */

    function esc(s) {
        return String(s == null ? '' : s).replace(/&/g, '&amp;')
            .replace(/</g, '&lt;').replace(/>/g, '&gt;')
            .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
    }
    function pad2(n) { return n < 10 ? '0' + n : '' + n; }
    function fmtClock(sec) {
        var d = new Date(sec * 1000);
        return pad2(d.getHours()) + ':' + pad2(d.getMinutes()) + ':' + pad2(d.getSeconds());
    }
    function fmtClockMs(ms) {
        if (!ms) return '—';
        return fmtClock(Math.floor(ms / 1000));
    }
    function fmtAgo(sec) {
        sec = Math.max(0, Math.floor(sec));
        if (sec < 60) return sec + ' 秒前';
        if (sec < 3600) return Math.floor(sec / 60) + ' 分钟前';
        return Math.floor(sec / 3600) + ' 小时前';
    }
    function nowSec() { return Date.now() / 1000; }
    function winKey(instId, roleId, hwnd) {
        return String(instId) + '|' + String(roleId || '') + '|' + String(hwnd || 0);
    }

    function showToast(msg, isErr) {
        elToast.textContent = String(msg || '');
        elToast.classList.toggle('err', !!isErr);
        elToast.classList.add('show');
        if (S.toastTimer) clearTimeout(S.toastTimer);
        S.toastTimer = setTimeout(function () { elToast.classList.remove('show'); }, 3200);
    }

    function readJson(key, fallback) {
        try {
            var raw = localStorage.getItem(key);
            return raw ? JSON.parse(raw) : fallback;
        } catch (e) { return fallback; }
    }
    function writeJson(key, val) {
        try { localStorage.setItem(key, JSON.stringify(val)); } catch (e) {}
    }

    /* ================= 令牌存储 ================= */

    function tokenKey(instanceId) { return 'lan_token:' + instanceId; }
    function getToken(instanceId) {
        try { return localStorage.getItem(tokenKey(instanceId)) || ''; } catch (e) { return ''; }
    }
    function setToken(instanceId, token) {
        try { localStorage.setItem(tokenKey(instanceId), token); } catch (e) {}
    }
    function clearToken(instanceId) {
        try { localStorage.removeItem(tokenKey(instanceId)); } catch (e) {}
    }

    /* ================= 网络 ================= */

    function fetchJson(url, opts, timeoutMs) {
        opts = opts || {};
        var ctrl = typeof AbortController !== 'undefined' ? new AbortController() : null;
        var timer = null;
        if (ctrl) {
            timer = setTimeout(function () { ctrl.abort(); }, timeoutMs || FETCH_TIMEOUT_MS);
            opts.signal = ctrl.signal;
        }
        opts.cache = 'no-store';
        return fetch(url, opts).then(function (resp) {
            if (timer) clearTimeout(timer);
            return resp.text().then(function (text) {
                var data = null;
                try { data = text ? JSON.parse(text) : null; } catch (e) { data = null; }
                if (!resp.ok) {
                    var err = new Error((data && (data.error || data.detail)) || ('HTTP ' + resp.status));
                    err.status = resp.status;
                    err.data = data;
                    throw err;
                }
                return data || {};
            });
        }, function (e) {
            if (timer) clearTimeout(timer);
            var err = new Error(e && e.name === 'AbortError' ? '请求超时' : ((e && e.message) || '网络错误'));
            err.status = 0;
            throw err;
        });
    }

    function authHeaders(token, extra) {
        var h = { 'Authorization': 'Bearer ' + token };
        if (extra) for (var k in extra) h[k] = extra[k];
        return h;
    }
    function instBase(inst) { return inst.self ? '' : inst.base; }

    function browserLabel() {
        var ua = navigator.userAgent || '';
        var br = '浏览器';
        if (ua.indexOf('Edg/') >= 0) br = 'Edge';
        else if (ua.indexOf('Chrome/') >= 0) br = 'Chrome';
        else if (ua.indexOf('Firefox/') >= 0) br = 'Firefox';
        else if (ua.indexOf('Safari/') >= 0) br = 'Safari';
        var os = '';
        if (ua.indexOf('Windows') >= 0) os = 'Windows';
        else if (ua.indexOf('Android') >= 0) os = 'Android';
        else if (ua.indexOf('iPhone') >= 0 || ua.indexOf('iPad') >= 0) os = 'iOS';
        else if (ua.indexOf('Mac OS') >= 0) os = 'macOS';
        else if (ua.indexOf('Linux') >= 0) os = 'Linux';
        return br + (os ? ' · ' + os : '') + '（局域网统一页）';
    }

    /* ================= 实例视图 / 发现 ================= */

    function visibleInstances() {
        var out = [];
        S.instances.forEach(function (inst) {
            if (!inst.online && S.hiddenOffline.has(inst.instance_id)) return;
            out.push(inst);
        });
        return out;
    }

    function newInstanceView(info) {
        var token = getToken(info.instance_id);
        return {
            instance_id: info.instance_id,
            device: info.device || '',
            display_name: info.display_name || info.instance_id,
            host: info.host || '',
            http_port: info.http_port || 0,
            base: info.base || '',
            self: !!info.self,
            online: info.online !== false,
            last_seen: info.last_seen || nowSec(),
            authState: token ? 'paired' : 'unauthorized',
            pendingRequestId: '',
            pairMsg: '',
            state: null,
            schemes: null,
            recent_errors: [],
            lastOkAt: 0,
            reachable: true,
            fetchError: '',
            busy: false,
            startedAt: info.started_at || 0,
            stream: null,
            streamGen: 0,
            streamError: ''
        };
    }

    function discoverTick() {
        if (document.visibilityState === 'hidden') return Promise.resolve();
        return fetchJson('/api/discover').then(function (data) {
            S.originOk = true;
            S.lastDiscoverAt = nowSec();
            var list = [];
            if (data.self) list.push(Object.assign({}, data.self, { self: true, online: true, base: '', host: '' }));
            (data.peers || []).forEach(function (p) {
                if (!p || !p.instance_id) return;
                var host = p.ip || p.host || '';
                if (!host || !p.http_port) return;
                list.push(Object.assign({}, p, {
                    self: false,
                    base: 'http://' + host + ':' + p.http_port,
                    host: host
                }));
            });
            var seen = new Set();
            list.forEach(function (info) {
                seen.add(info.instance_id);
                var old = S.instances.get(info.instance_id);
                var view = old ? Object.assign(old, {
                    device: info.device || old.device,
                    display_name: info.display_name || old.display_name,
                    host: info.self ? '' : (info.host || old.host),
                    http_port: info.http_port || old.http_port,
                    base: info.self ? '' : (info.base || old.base),
                    self: !!info.self,
                    online: info.online !== false,
                    last_seen: info.last_seen || old.last_seen
                }) : newInstanceView(info);
                S.instances.set(info.instance_id, view);
                if (view.online && S.hiddenOffline.delete(info.instance_id)) {
                    writeJson('lan_hidden_offline', Array.from(S.hiddenOffline));
                }
            });
            S.instances.forEach(function (view, id) {
                if (!seen.has(id)) view.online = false;
            });
            S.instances.forEach(function (inst) {
                if (!inst.online) {
                    if (inst.stream) stopStream(inst);
                    abortFramesForInstance(inst.instance_id);
                    return;
                }
                if (inst.authState === 'paired' && !getToken(inst.instance_id)) {
                    inst.authState = 'unauthorized';
                    inst.state = null;
                    inst.schemes = null;
                    inst.recent_errors = [];
                    S.layoutSig = '';
                }
                if (inst.authState === 'paired' && getToken(inst.instance_id)) {
                    if (!inst.state) refreshInstanceState(inst).then(scheduleRender);
                    ensureStream(inst);
                } else {
                    if (inst.stream) stopStream(inst);
                }
            });
            scheduleRender();
        }).catch(function () {
            S.originOk = false;
            scheduleRender();
        });
    }

    function scheduleDiscover() {
        clearTimeout(S.discoverTimer);
        S.discoverTimer = setTimeout(function () {
            discoverTick().then(scheduleDiscover, scheduleDiscover);
        }, DISCOVER_INTERVAL_MS);
    }

    /* ================= 实时状态推送（SSE）与兜底轮询 ================= */

    function stopStream(inst) {
        var st = inst.stream;
        if (!st) return;
        inst.stream = null;
        st.gen = null;
        if (st.retryTimer) { clearTimeout(st.retryTimer); st.retryTimer = null; }
        if (st.ctrl) { try { st.ctrl.abort(); } catch (e) {} }
    }

    function ensureStream(inst) {
        if (!inst.online || inst.authState !== 'paired' || !getToken(inst.instance_id)) return;
        if (inst.stream) return;
        startStream(inst);
    }

    function startStream(inst) {
        var token = getToken(inst.instance_id);
        if (!inst.online || inst.authState !== 'paired' || !token || inst.stream) return;
        var ctrl = new AbortController();
        var gen = (inst.streamGen = (inst.streamGen || 0) + 1);
        var st = {
            gen: gen, ctrl: ctrl, connected: false, lastEventAt: 0,
            failures: 0, retryTimer: null
        };
        inst.stream = st;
        fetch(instBase(inst) + '/api/events', {
            headers: authHeaders(token), cache: 'no-store', signal: ctrl.signal
        }).then(function (resp) {
            if (!inst.stream || inst.stream !== st || inst.streamGen !== gen) return null;
            if (resp.status === 401) { handleAuthLost(inst); return null; }
            if (!resp.ok || !resp.body) throw new Error('实时连接失败（HTTP ' + resp.status + '）');
            st.connected = true;
            st.failures = 0;
            st.lastEventAt = Date.now();
            inst.reachable = true;
            inst.fetchError = '';
            inst.streamError = '';
            if (!inst.state) refreshInstanceState(inst).then(scheduleRender);
            scheduleRender();
            var reader = resp.body.getReader();
            var decoder = new TextDecoder('utf-8');
            var buf = '';
            function pump() {
                return reader.read().then(function (res) {
                    if (!inst.stream || inst.stream !== st || inst.streamGen !== gen) return null;
                    if (res.done) throw new Error('实时连接已关闭');
                    buf += decoder.decode(res.value, { stream: true });
                    var idx;
                    while ((idx = buf.indexOf('\n\n')) >= 0) {
                        var block = buf.slice(0, idx);
                        buf = buf.slice(idx + 2);
                        handleSseBlock(inst, st, block);
                    }
                    if (buf.length > 512 * 1024) buf = '';
                    return pump();
                });
            }
            return pump();
        }).catch(function (err) {
            if (!inst.stream || inst.stream !== st || inst.streamGen !== gen) return;
            if (err && err.name === 'AbortError') return;
            st.connected = false;
            inst.streamError = (err && err.message) || '实时连接已断开';
            scheduleStreamRetry(inst, st);
            scheduleRender();
        });
    }

    function scheduleStreamRetry(inst, st) {
        if (!inst.stream || inst.stream !== st) return;
        if (st.retryTimer) return;
        st.failures = (st.failures || 0) + 1;
        var delay = Math.min(STREAM_RETRY_MAX,
            STREAM_RETRY_MIN * Math.pow(2, Math.min(3, st.failures - 1)));
        st.retryTimer = setTimeout(function () {
            st.retryTimer = null;
            if (!inst.stream || inst.stream !== st) return;
            stopStream(inst);
            if (inst.online && inst.authState === 'paired' && getToken(inst.instance_id)) {
                startStream(inst);
                refreshInstanceState(inst).then(scheduleRender);
            }
        }, delay);
    }

    function handleSseBlock(inst, st, block) {
        if (!inst.stream || inst.stream !== st) return;
        var event = 'message';
        var dataLines = [];
        var lines = block.split(/\r?\n/);
        for (var i = 0; i < lines.length; i++) {
            var line = lines[i];
            if (!line) continue;
            if (line.charAt(0) === ':') { st.lastEventAt = Date.now(); continue; }
            var idx = line.indexOf(':');
            var field = idx >= 0 ? line.slice(0, idx) : line;
            var val = idx >= 0 ? line.slice(idx + 1) : '';
            if (val.charAt(0) === ' ') val = val.slice(1);
            if (field === 'event') event = val;
            else if (field === 'data') dataLines.push(val);
        }
        st.lastEventAt = Date.now();
        if (event === 'state' && dataLines.length) {
            try {
                applyStatePayload(inst, JSON.parse(dataLines.join('\n')));
            } catch (e) { /* 坏帧忽略，下一帧状态会覆盖 */ }
        }
    }

    function applyStatePayload(inst, payload) {
        inst.state = (payload && payload.state) || {};
        inst.schemes = (payload && payload.schemes) || {};
        inst.recent_errors = (payload && payload.recent_errors) || [];
        inst.lastOkAt = nowSec();
        inst.reachable = true;
        inst.fetchError = '';
        inst.authState = 'paired';
        S.updatedAt = Date.now();
        scheduleRender();
    }

    function handleAuthLost(inst) {
        stopStream(inst);
        abortFramesForInstance(inst.instance_id);
        clearToken(inst.instance_id);
        inst.authState = 'unauthorized';
        inst.state = null;
        inst.schemes = null;
        inst.recent_errors = [];
        inst.pairMsg = '授权已失效（可能已在实例面板撤销），请重新申请';
        if (S.logs && S.logs.instId === inst.instance_id) closeLogs();
        if (S.focus && S.focus.instId === inst.instance_id) closeFocus();
        S.layoutSig = '';
        scheduleRender();
    }

    function refreshInstanceState(inst) {
        if (!inst.online) return Promise.resolve();
        if (inst.authState === 'pending' || inst.authState === 'denied') return Promise.resolve();
        var token = getToken(inst.instance_id);
        if (!token) {
            if (inst.authState !== 'unauthorized') {
                inst.authState = 'unauthorized';
                inst.state = null;
                S.layoutSig = '';
            }
            return Promise.resolve();
        }
        return fetchJson(instBase(inst) + '/api/state', {
            headers: authHeaders(token)
        }).then(function (data) {
            inst.authState = 'paired';
            applyStatePayload(inst, data);
        }).catch(function (err) {
            if (err && err.status === 401) {
                handleAuthLost(inst);
            } else {
                inst.reachable = false;
                inst.fetchError = (err && err.message) || '无法连接';
                scheduleRender();
            }
        });
    }

    function streamWatchdog() {
        var changed = false;
        S.instances.forEach(function (inst) {
            if (!inst.online || inst.authState !== 'paired' || !getToken(inst.instance_id)) {
                if (inst.stream) { stopStream(inst); changed = true; }
                return;
            }
            if (inst.stream && inst.stream.connected) {
                if (inst.stream.lastEventAt && Date.now() - inst.stream.lastEventAt > STREAM_STALE_MS) {
                    stopStream(inst);
                    startStream(inst);
                    changed = true;
                }
            } else if (!inst.stream) {
                startStream(inst);
                changed = true;
            }
        });
        if (changed) scheduleRender();
    }

    function fallbackPollTick() {
        if (document.visibilityState === 'hidden') return;
        var jobs = [];
        S.instances.forEach(function (inst) {
            if (!inst.online || inst.authState !== 'paired') return;
            if (inst.stream && inst.stream.connected) return;
            jobs.push(refreshInstanceState(inst));
        });
        if (jobs.length) Promise.all(jobs).then(scheduleRender);
        streamWatchdog();
    }

    /* ================= 配对授权 ================= */

    function pollPendingPairs() {
        if (document.visibilityState === 'hidden') return;
        S.instances.forEach(function (inst) {
            if (inst.authState !== 'pending' || !inst.pendingRequestId) return;
            var url = instBase(inst) + '/api/pair/status?request_id=' +
                encodeURIComponent(inst.pendingRequestId);
            fetchJson(url).then(function (data) {
                if (inst.authState !== 'pending') return;
                if (data.state === 'approved' && data.token) {
                    setToken(inst.instance_id, data.token);
                    inst.authState = 'paired';
                    inst.pendingRequestId = '';
                    inst.pairMsg = '';
                    showToast('已获得「' + inst.display_name + '」授权');
                    S.layoutSig = '';
                    refreshInstanceState(inst).then(function () {
                        ensureStream(inst);
                        scheduleRender();
                    });
                } else if (data.state === 'denied') {
                    inst.authState = 'denied';
                    inst.pendingRequestId = '';
                    inst.pairMsg = '本机控制面板拒绝了授权申请';
                    scheduleRender();
                } else if (data.state === 'expired') {
                    inst.authState = 'unauthorized';
                    inst.pendingRequestId = '';
                    inst.pairMsg = '授权申请已过期，请重新申请';
                    scheduleRender();
                }
            }).catch(function () {});
        });
    }

    function requestPair(inst) {
        if (!inst.online) { showToast('实例离线，无法申请授权', true); return; }
        inst.pairMsg = '';
        fetchJson(instBase(inst) + '/api/pair/request', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ client_label: browserLabel() })
        }).then(function (data) {
            if (!data.request_id) throw new Error('未返回申请编号');
            inst.authState = 'pending';
            inst.pendingRequestId = data.request_id;
            inst.pairMsg = '';
            scheduleRender();
            showToast('已发送授权申请，请到该实例的本机控制面板点击「允许」');
        }).catch(function (err) {
            inst.pairMsg = '发送申请失败：' + ((err && err.message) || '网络错误');
            scheduleRender();
            showToast(inst.pairMsg, true);
        });
    }

    function postAction(inst, body) {
        var token = getToken(inst.instance_id);
        if (!token) { showToast('尚未授权此实例', true); return Promise.resolve(null); }
        if (inst.busy) return Promise.resolve(null);
        inst.busy = true;
        scheduleRender();
        return fetchJson(instBase(inst) + '/api/action', {
            method: 'POST',
            headers: authHeaders(token, { 'Content-Type': 'application/json' }),
            body: JSON.stringify(body)
        }, 30000).then(function (data) {
            inst.busy = false;
            var res = data && data.result;
            if (res && res.status === 'error') {
                showToast(res.msg || '操作失败', true);
            } else if (res && res.status === 'success' && body.action === 'switch_scheme') {
                showToast('已切换方案：' + (body.name || ''));
            }
            return refreshInstanceState(inst).then(scheduleRender);
        }).catch(function (err) {
            inst.busy = false;
            showToast('操作失败：' + ((err && err.message) || '网络错误'), true);
            scheduleRender();
        });
    }

    /* ================= 行状态判定 ================= */

    function recentErrors(inst) {
        var now = nowSec();
        return (inst.recent_errors || []).filter(function (e) {
            return e && (now - (e.t || 0)) <= RECENT_ERROR_MS / 1000;
        });
    }

    function rowHasRecentError(inst, row) {
        var label = row && row.label ? '[' + row.label + ']' : '';
        if (!label) return false;
        return recentErrors(inst).some(function (e) {
            return e && e.text && e.text.indexOf(label) >= 0;
        });
    }

    function rowIsProblem(inst, row) {
        return !row.logged_in || !!row.duplicate || !!row.other_instance ||
            !!row.window_busy || rowHasRecentError(inst, row);
    }

    function primaryStatus(inst, row) {
        if (!inst.online) return ['离线', 'idle'];
        if (!row.live) return ['已关闭', 'err'];
        if (!row.logged_in) return ['未登录', 'err'];
        if (row.duplicate) return ['重复登录', 'err'];
        if (row.other_instance) return ['其他实例运行中', 'warn'];
        if (row.window_busy) return ['窗口被占用', 'warn'];
        if (row.running || row.role_running) return ['运行中', 'run'];
        if (!row.enabled) return ['未加入多开', 'idle'];
        return ['未运行', 'idle'];
    }

    function extraFlags(inst, row, primaryLabel) {
        var flags = [];
        if (!row.live) flags.push(['已关闭', 'err']);
        if (row.duplicate) flags.push(['重复登录', 'err']);
        if (row.other_instance) flags.push(['另一实例运行中', 'warn']);
        if (row.window_busy) flags.push(['窗口被占用', 'warn']);
        if (!row.logged_in) flags.push(['未登录', 'err']);
        if (rowHasRecentError(inst, row)) flags.push(['有告警', 'err']);
        if (!row.enabled) flags.push(['未加入多开', 'idle']);
        return flags.filter(function (f) { return f[0] !== primaryLabel; });
    }

    function statusParts(row) {
        var st = row.status || null;
        var parts = [];
        if (st) {
            if (st.phase) parts.push('<span class="phase">' + esc(st.phase) + '</span>');
            if (st.task) parts.push('<span class="task">' + esc(st.task) + '</span>');
            if (st.progress) parts.push('<span class="s-progress">' + esc(st.progress) + '</span>');
            if (st.battle) parts.push('<span class="s-sub">' + esc(st.battle) + '</span>');
            if (st.team) parts.push('<span class="s-sub">' + esc(st.team) + '</span>');
            if (st.bars) parts.push('<span class="s-sub">' + esc(st.bars) + '</span>');
        }
        return parts.join('');
    }

    function progressInfo(row) {
        var p = row.progress || null;
        var running = !!(row.running || row.role_running);
        var st = row.status || null;
        var caption = '今日进度';
        var shown = p;
        if (running && st && st.task && p && p.per_task && p.per_task[st.task]) {
            var t = p.per_task[st.task];
            shown = { done: t.done || 0, total: t.count || 0, percent: t.percent || 0 };
            caption = '当前任务 · ' + st.task;
        }
        if (!shown || (!shown.total && !shown.done && !shown.percent)) {
            return { pct: 0, label: '—', caption: caption };
        }
        var pct = Math.max(0, Math.min(100, Number(shown.percent) || 0));
        var done = Math.max(0, Number(shown.done) || 0);
        var total = Math.max(0, Number(shown.total) || 0);
        var label;
        if (total > 0) label = Math.min(done, total) + '/' + total + ' · ' + pct + '%';
        else if (done) label = done + ' 轮';
        else label = '0 轮';
        return { pct: pct, label: label, caption: caption };
    }

    function idleMatch(row) {
        return !row.running && !row.role_running && row.logged_in && row.live &&
            row.enabled && !row.other_instance && !row.window_busy && !row.duplicate;
    }

    function filterMatch(inst, row, key) {
        var q = S.query.trim().toLowerCase();
        if (q) {
            var hay = [row.label, row.role_id, row.key, row.server, row.name,
                inst.display_name, inst.device, inst.instance_id, key].join(' ').toLowerCase();
            if (hay.indexOf(q) < 0) return false;
        }
        switch (S.filter) {
            case 'problem': return !!inst.online && rowIsProblem(inst, row);
            case 'running': return !!(row.running || row.role_running);
            case 'idle': return !!inst.online && idleMatch(row);
            case 'offline': return !inst.online;
            default: return true;
        }
    }

    /* ================= DOM 模板 ================= */

    var ICON_LOG = '<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M4 6h16M4 12h16M4 18h10"/></svg>';
    var ICON_FOCUS = '<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M15 3h6v6M9 21H3v-6M21 3l-7 7M3 21l7-7"/></svg>';
    var ICON_CHEVRON = '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M6 9l6 6 6-6"/></svg>';
    var ICON_PIN = '<svg width="10" height="10" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 21s7-6.2 7-11a7 7 0 1 0-14 0c0 4.8 7 11 7 11z"/><circle cx="12" cy="10" r="2.4"/></svg>';

    function cardIdentity(row, roleId) {
        row = row || {};
        var server = String(row.server || '').trim();
        var name = String(row.name || '').trim();
        var label = String(row.label || '').trim();
        if (!name) {
            if (server && label.indexOf(server) === 0) {
                name = label.slice(server.length).replace(/^[\s·\-|/]+/, '').trim() || label;
            } else if (label) {
                name = label;
            } else {
                name = String(roleId || '');
            }
        }
        if (!server && name && label && label !== name) {
            var idx = label.lastIndexOf(name);
            if (idx > 0) server = label.slice(0, idx).trim();
        }
        return { server: server, name: name };
    }

    function schemeTaskParts(task) {
        var mode = String((task && task.mode) || '').trim();
        var n = Number(task && task.count);
        if (mode === '仅战斗') return { mode: mode, count: '持续', title: '持续运行' };
        if (!isFinite(n) || n <= 0) return { mode: mode, count: '不限', title: '不限次数' };
        return { mode: mode, count: '×' + Math.round(n), title: '今日上限 ' + Math.round(n) + ' 次' };
    }

    function schemeTaskList(tasks) {
        return Array.isArray(tasks) ? tasks.filter(function (t) {
            return t && String(t.mode || '').trim();
        }) : [];
    }

    function schemeTasksHtml(row, tasks, activeMode) {
        var list = schemeTaskList(tasks);
        if (!list.length) return '<span class="scheme-empty">未选择任务</span>';
        var per = (row && row.progress && row.progress.per_task) || {};
        return list.map(function (t) {
            var p = schemeTaskParts(t);
            var active = !!(activeMode && p.mode === activeMode);
            var tip = '任务 ' + p.mode + ' · ' + p.title;
            var pt = per[p.mode];
            if (pt && typeof pt === 'object') {
                var done = Number(pt.done) || 0;
                var count = Number(pt.count) || 0;
                tip += ' · 今日 ' + done + (count > 0 ? '/' + count : ' 轮');
            }
            return '<span class="task-chip' + (active ? ' active' : '') + '" title="' + esc(tip) + '">' +
                '<span class="tc-mode">' + esc(p.mode) + '</span>' +
                '<span class="tc-count">' + esc(p.count) + '</span></span>';
        }).join('');
    }

    function schemePanelHtml(row) {
        var name = String((row && row.scheme) || '').trim();
        var hasTasks = !!(row && Array.isArray(row.scheme_tasks));
        if (!name && !hasTasks) return '';
        var st = row.status || null;
        var running = !!(row.running || row.role_running);
        var activeMode = (running && st && st.task) ? String(st.task) : '';
        var count = schemeTaskList(row.scheme_tasks).length;
        var html = '<span class="scheme-cap">方案</span>' +
            (name ? '<span class="scheme-name" title="方案：' + esc(name) + '">' + esc(name) + '</span>' : '');
        if (hasTasks) {
            html += '<div class="scheme-tasks">' + schemeTasksHtml(row, row.scheme_tasks, activeMode) + '</div>';
        }
        if (hasTasks) {
            html += '<span class="scheme-meta">' + (count ? count + ' 项任务' : '') + '</span>';
        }
        return html;
    }

    function cardGridPlan(n) {
        if (n <= 1) return { cls: 'grid-one', w: 720, q: 72, liveW: 720, liveQ: 70 };
        if (n === 2) return { cls: 'grid-two', w: 560, q: 70, liveW: 640, liveQ: 68 };
        if (n <= 4) return { cls: 'grid-few', w: 480, q: 68, liveW: 640, liveQ: 68 };
        if (n <= 8) return { cls: 'grid-mid', w: 400, q: 64, liveW: 560, liveQ: 68 };
        return { cls: '', w: 360, q: 62, liveW: 560, liveQ: 68 };
    }

    function cardHtml(inst, row) {
        var roleId = String(row.role_id || row.key || '');
        var hwnd = Number(row.hwnd || 0) || 0;
        var ident = cardIdentity(row, roleId);
        var label = ident.name || roleId;
        var key = winKey(inst.instance_id, roleId, hwnd);
        var dev = inst.device || '未知设备';
        return '<article class="win-card" data-key="' + esc(key) + '" data-inst="' + esc(inst.instance_id) +
            '" data-device="' + esc(dev) + '" data-role="' + esc(roleId) +
            '" data-hwnd="' + esc(hwnd) + '" data-label="' + esc(label) + '">' +
            '<div class="thumb" role="button" tabindex="0" data-action="focus" data-key="' + esc(key) +
            '" aria-label="查看 ' + esc((ident.server ? ident.server + ' · ' : '') + label) + ' 详情与实时预览">' +
                '<img class="thumb-img" alt="" loading="lazy">' +
                '<div class="thumb-top"><span class="thumb-badges"><span class="pill sel sel-pill hidden">当前窗口</span><span class="pill status-pill"></span><span class="pill live-thumb hidden">实时</span></span><span class="thumb-time">—</span></div>' +
                '<div class="thumb-bottom"></div>' +
                '<div class="thumb-overlay">等待预览…</div>' +
            '</div>' +
            '<div class="card-body">' +
                '<div class="card-title">' +
                    (ident.server ? '<span class="server-badge" title="区名：' + esc(ident.server) + '">' +
                        ICON_PIN + '<span>' + esc(ident.server) + '</span></span>' : '') +
                    '<span class="win-name" title="角色名：' + esc(label) + '">' + esc(label) + '</span>' +
                    (roleId ? '<span class="card-id" title="角色ID">角色ID ' + esc(roleId) + '</span>' : '') +
                '</div>' +
                '<div class="card-flags"></div>' +
                '<div class="card-status"></div>' +
                '<div class="scheme-panel"></div>' +
                '<div class="card-progress">' +
                    '<span class="progress-cap">今日进度</span>' +
                    '<div class="bar"><i></i></div>' +
                    '<span class="bar-label">—</span>' +
                '</div>' +
                '<div class="card-actions">' +
                    '<button class="btn sm" type="button" data-role="primary" data-key="' + esc(key) + '"></button>' +
                    '<span class="grow"></span>' +
                    '<button class="btn sm" type="button" data-action="logs" data-key="' + esc(key) +
                    '" title="查看日志" aria-label="查看日志">' + ICON_LOG + '<span class="btn-label">日志</span></button>' +
                    '<button class="btn sm" type="button" data-action="focus" data-key="' + esc(key) +
                    '" title="窗口详情" aria-label="窗口详情">' + ICON_FOCUS + '<span class="btn-label">详情</span></button>' +
                '</div>' +
            '</div>' +
        '</article>';
    }

    function placeholderHtml(inst, kind) {
        var id = esc(inst.instance_id);
        if (kind === 'pair-online') {
            var busy = inst.authState === 'pending';
            var denied = inst.authState === 'denied';
            var text = busy ? '已发送授权申请，等待该实例本机控制面板点击「允许」…'
                : (denied ? esc(inst.pairMsg || '本机拒绝了授权申请')
                    : '尚未授权此浏览器访问。点击申请后，请到该程序的本机控制面板点击「允许」。');
            return '<div class="inst-placeholder">' +
                '<svg class="ph-icon" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="4" y="11" width="16" height="10" rx="2"/><path d="M8 11V8a4 4 0 0 1 8 0v3"/></svg>' +
                '<div class="ph-text' + (denied ? ' pair-msg err' : (busy ? ' pair-msg' : '')) + '">' + text + '</div>' +
                (busy ? '' : '<button class="btn sm primary" type="button" data-action="pair" data-inst="' + id + '">' +
                    (denied ? '重新申请' : '申请授权') + '</button>') +
                '</div>';
        }
        if (kind === 'offline') {
            var last = inst.last_seen ? ('最后在线 ' + fmtAgo(Math.max(0, nowSec() - inst.last_seen))) : '离线';
            return '<div class="inst-placeholder">' +
                '<svg class="ph-icon" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M3 3l18 18M8.5 18.5a5 5 0 0 0 7 0M5 14a9 9 0 0 1 3-2M19 14a9 9 0 0 0-3.5-2.3M2 9a14 14 0 0 1 4.5-2.8M22 9a14 14 0 0 0-9.2-3.6"/></svg>' +
                '<div class="ph-text pair-msg">离线 · ' + esc(last) + '（等待实例重新上线）</div>' +
                '<button class="btn sm ghost" type="button" data-action="dismiss" data-inst="' + id + '">清除离线行</button>' +
                '</div>';
        }
        if (kind === 'connecting') {
            return '<div class="inst-placeholder"><div class="ph-text">正在读取实例状态…</div></div>';
        }
        return '<div class="inst-placeholder"><div class="ph-text">该实例当前没有检测到游戏窗口。</div></div>';
    }

    function instanceShortName(inst) {
        var name = inst.display_name || inst.instance_id || '';
        var dev = inst.device || '';
        if (dev && name.indexOf(dev) === 0) {
            var rest = name.slice(dev.length).replace(/^\s*[·\-|/]\s*/, '').trim();
            if (rest) return rest;
        }
        return name;
    }

    function renderInstanceBlock(inst) {
        var id = esc(inst.instance_id);
        var rows = (inst.state && Array.isArray(inst.state.rows)) ? inst.state.rows : [];
        var hadState = !!(inst.state && Array.isArray(inst.state.rows));
        var hasGrid = inst.authState === 'paired' && hadState && rows.length > 0;
        var body;
        if (hasGrid) {
            var plan = cardGridPlan(rows.length);
            body = '<div class="card-grid' + (plan.cls ? ' ' + plan.cls : '') + '">' + rows.map(function (row) {
                return cardHtml(inst, row);
            }).join('') + '</div>';
        } else if (inst.authState !== 'paired') {
            body = placeholderHtml(inst, inst.online ? 'pair-online' : 'offline');
        } else if (!inst.online) {
            body = placeholderHtml(inst, hadState && !rows.length ? 'empty' : 'offline');
        } else if (!hadState) {
            body = placeholderHtml(inst, 'connecting');
        } else {
            body = placeholderHtml(inst, 'empty');
        }
        var actions = '';
        if (!inst.online) {
            actions = '<button class="btn sm ghost" type="button" data-action="dismiss" data-inst="' + id + '">清除离线行</button>';
        } else if (inst.authState === 'paired') {
            actions = '<button class="btn sm start" type="button" data-action="start_all" data-inst="' + id + '" title="启动该实例内全部已勾选窗口">全部启动</button>' +
                '<button class="btn sm danger" type="button" data-action="stop_all" data-inst="' + id + '" title="停止该实例内全部运行窗口">全部停止</button>';
        }
        return '<section class="instance-block' + (inst.online ? '' : ' offline') + '" data-inst="' + id + '">' +
            '<div class="inst-head">' +
                '<span class="dot ' + (inst.online ? 'on' : 'off') + '"></span>' +
                '<span class="inst-name">' + esc(instanceShortName(inst)) + '</span>' +
                '<span class="inst-meta"></span>' +
                '<span class="live-badge"></span>' +
                '<span class="inst-alert-badge hidden"></span>' +
                '<span class="spacer"></span>' +
                '<div class="inst-actions">' + actions + '</div>' +
            '</div>' +
            '<div class="inst-body">' + body + '</div>' +
            '</section>';
    }

    /* ================= 布局构建与帧状态 ================= */

    function layoutSignature(list) {
        return JSON.stringify(list.map(function (inst) {
            var rows = (inst.state && Array.isArray(inst.state.rows)) ? inst.state.rows : [];
            return [
                inst.instance_id, inst.device, inst.display_name, inst.host,
                inst.http_port, inst.self, inst.online, inst.authState,
                !!inst.state, inst.pairMsg,
                rows.map(function (r) {
                    return [r.role_id || r.key || '', r.hwnd || 0, r.label || '',
                        r.server || '', r.name || ''];
                })
            ];
        }));
    }

    function ensureFrame(card) {
        var key = card.dataset.key;
        var fr = S.frames.get(key);
        if (!fr) {
            fr = {
                key: key, instId: card.dataset.inst, roleId: card.dataset.role || '',
                hwnd: Number(card.dataset.hwnd || 0) || 0,
                label: card.dataset.label || card.dataset.role || '',
                url: '', updatedAt: 0, error: '', errorFatal: false,
                loading: false, controller: null,
                live: null, liveGen: 0, staticRequested: false, intersecting: false,
                frameW: 0, frameQ: 0
            };
            S.frames.set(key, fr);
        } else {
            fr.instId = card.dataset.inst;
            fr.roleId = card.dataset.role || fr.roleId;
            fr.hwnd = Number(card.dataset.hwnd || 0) || fr.hwnd;
            fr.label = card.dataset.label || fr.label;
        }
        return fr;
    }

    function collectCard(card) {
        var key = card.dataset.key;
        return {
            key: key,
            instId: card.dataset.inst,
            device: card.dataset.device || '',
            chromeSig: '',
            els: {
                card: card,
                thumb: card.querySelector('.thumb'),
                img: card.querySelector('.thumb-img'),
                overlay: card.querySelector('.thumb-overlay'),
                time: card.querySelector('.thumb-time'),
                statusPill: card.querySelector('.status-pill'),
                selPill: card.querySelector('.sel-pill'),
                liveThumb: card.querySelector('.live-thumb'),
                bottom: card.querySelector('.thumb-bottom'),
                flags: card.querySelector('.card-flags'),
                status: card.querySelector('.card-status'),
                scheme: card.querySelector('.scheme-panel'),
                progressCap: card.querySelector('.progress-cap'),
                bar: card.querySelector('.bar > i'),
                barLabel: card.querySelector('.bar-label'),
                primary: card.querySelector('[data-role="primary"]')
            }
        };
    }

    function cleanupFrames() {
        var dead = [];
        S.frames.forEach(function (fr, key) {
            if (!S.cards.has(key)) dead.push(key);
        });
        dead.forEach(function (key) {
            var fr = S.frames.get(key);
            if (!fr) return;
            if (fr.live && fr.live.ctrl) { try { fr.live.ctrl.abort(); } catch (e) {} }
            if (fr.controller) { try { fr.controller.abort(); } catch (e) {} }
            if (fr.url) { try { URL.revokeObjectURL(fr.url); } catch (e) {} }
            S.frames.delete(key);
        });
    }

    function buildLayout(list) {
        S.cards.clear();
        S.deviceEls.clear();
        S.instanceEls.clear();
        var groups = new Map();
        list.forEach(function (inst) {
            var dev = inst.device || '未知设备';
            if (!groups.has(dev)) groups.set(dev, []);
            groups.get(dev).push(inst);
        });
        var devNames = Array.from(groups.keys()).sort();
        var html = '';
        devNames.forEach(function (dev) {
            var insts = groups.get(dev).sort(function (a, b) {
                return String(a.display_name).localeCompare(String(b.display_name), 'zh');
            });
            var collapsed = S.collapsedDevices.has(dev);
            html += '<section class="device-section' + (collapsed ? ' collapsed' : '') +
                '" data-device="' + esc(dev) + '">' +
                '<div class="device-head">' +
                    '<button class="collapse-btn" type="button" data-action="toggle_device" data-device="' +
                    esc(dev) + '" aria-expanded="' + (collapsed ? 'false' : 'true') +
                    '" aria-label="展开或收起 ' + esc(dev) + '">' + ICON_CHEVRON + '</button>' +
                    '<span class="device-name">' + esc(dev) + '</span>' +
                    '<span class="device-meta" data-dev-meta></span>' +
                    '<span class="spacer"></span>' +
                    '<span class="device-meta" data-dev-alert></span>' +
                '</div>' +
                '<div class="device-body">' + insts.map(renderInstanceBlock).join('') + '</div>' +
                '</section>';
        });
        elLayout.innerHTML = html;

        elLayout.querySelectorAll('.device-section').forEach(function (sec) {
            S.deviceEls.set(sec.dataset.device, {
                section: sec,
                meta: sec.querySelector('[data-dev-meta]'),
                alert: sec.querySelector('[data-dev-alert]')
            });
        });
        elLayout.querySelectorAll('.instance-block').forEach(function (block) {
            var instId = block.dataset.inst;
            S.instanceEls.set(instId, {
                block: block,
                meta: block.querySelector('.inst-meta'),
                live: block.querySelector('.live-badge'),
                alert: block.querySelector('.inst-alert-badge'),
                startAll: block.querySelector('[data-action="start_all"]'),
                stopAll: block.querySelector('[data-action="stop_all"]')
            });
            block.querySelectorAll('.win-card').forEach(function (cardEl) {
                var card = collectCard(cardEl);
                S.cards.set(card.key, card);
                var fr = ensureFrame(cardEl);
                updateFrameDom(fr.key);
            });
        });
        cleanupFrames();
        // 卡片滚出 DOM（如实例离线重建）时清理悬停态
        if (S.hoverKey && !S.cards.has(S.hoverKey)) S.hoverKey = '';
        updateAllChrome();
        // 懒加载一帧静图：进入视口（含上下余量）才取，悬停时由实时流接管
        if (S.observer) {
            S.observer.disconnect();
            S.cards.forEach(function (card) { S.observer.observe(card.els.card); });
        } else {
            S.cards.forEach(function (card) { requestStaticFrame(card.key); });
        }
        updatePreviewStatus();
    }

    /* ================= 增量更新 ================= */

    function findWindow(instId, roleId, hwnd) {
        var inst = S.instances.get(instId);
        if (!inst) return null;
        var rows = (inst.state && Array.isArray(inst.state.rows)) ? inst.state.rows : [];
        for (var i = 0; i < rows.length; i++) {
            var r = rows[i];
            if (String(r.role_id || r.key || '') === String(roleId) &&
                (!hwnd || Number(r.hwnd || 0) === Number(hwnd))) {
                return { inst: inst, row: r };
            }
        }
        return { inst: inst, row: null };
    }

    function frameErrorText(data) {
        var reason = (data && data.reason) || 'error';
        var map = {
            busy: '截图处理中，稍后重试',
            no_window: (data && data.detail) || '未找到该角色的游戏窗口',
            minimized: (data && data.detail) || '窗口已最小化',
            capture_failed: '截图失败（窗口可能已关闭）',
            encode_failed: (data && data.detail) || '预览编码失败',
            bad_request: (data && data.detail) || '缺少窗口参数',
            error: (data && data.detail) || '截图异常'
        };
        return map[reason] || ('失败：' + reason);
    }

    function updateFrameDom(key) {
        var card = S.cards.get(key);
        var fr = S.frames.get(key);
        if (!card || !fr) return;
        var els = card.els;
        var inst = S.instances.get(fr.instId);
        var online = !!(inst && inst.online);
        var authLost = !!(inst && inst.authState !== 'paired');
        if (fr.url) {
            if (els.img.getAttribute('src') !== fr.url) els.img.src = fr.url;
            els.img.alt = (fr.label || '') + ' 实时预览';
        } else if (els.img.getAttribute('src')) {
            els.img.removeAttribute('src');
        }
        var overlayText = '';
        var overlayClass = 'thumb-overlay';
        if (!inst) {
            overlayText = '实例已不存在';
        } else if (!online) {
            overlayText = '离线';
        } else if (authLost) {
            overlayText = '未授权';
        } else if (fr.error) {
            overlayText = fr.error;
            overlayClass = fr.url ? 'thumb-overlay soft' : 'thumb-overlay';
        } else if (!fr.url && !(fr.live && fr.live.lastFrameAt)) {
            overlayText = (fr.live && fr.live.active) ? '实时连接中…'
                : (fr.loading ? '加载中…' : '等待预览…');
        }
        if (overlayText) {
            els.overlay.textContent = overlayText;
            els.overlay.className = overlayClass;
        } else {
            els.overlay.className = 'thumb-overlay hidden';
            els.overlay.textContent = '';
        }
        var hasLiveFrame = !!(fr.live && fr.live.lastFrameAt);
        var dim = !inst || !online || (!fr.live && !!fr.error) || (!fr.url && !hasLiveFrame);
        els.img.classList.toggle('dim', dim);
        var streaming = !!(fr.live && fr.live.active);
        els.card.classList.toggle('streaming', streaming);
        if (els.liveThumb) els.liveThumb.classList.toggle('hidden', !streaming);
        if (fr.updatedAt) {
            els.time.textContent = fmtClockMs(fr.updatedAt);
            els.time.title = '最后预览时间 ' + new Date(fr.updatedAt).toLocaleString();
            els.time.classList.remove('stale');
        } else {
            els.time.textContent = '—';
            els.time.title = '尚未获取预览';
            els.time.classList.remove('stale');
        }
    }

    function updateCardChrome(card) {
        var fr = S.frames.get(card.key);
        var inst = S.instances.get(card.instId);
        if (!fr || !inst) return;
        var target = findWindow(card.instId, fr.roleId, fr.hwnd);
        var row = target && target.row;
        var els = card.els;
        if (!row) {
            els.card.classList.add('offline');
            els.statusPill.textContent = '已关闭';
            els.statusPill.className = 'pill status-pill';
            if (els.selPill) els.selPill.classList.add('hidden');
            els.bottom.innerHTML = '';
            els.bottom.style.display = 'none';
            els.flags.innerHTML = '';
            els.status.innerHTML = '<span class="muted">窗口已关闭或状态尚未同步</span>';
            if (els.scheme) { els.scheme.innerHTML = ''; els.scheme.classList.add('hidden'); }
            if (els.progressCap) els.progressCap.textContent = '今日进度';
            els.bar.style.width = '0%';
            els.barLabel.textContent = '—';
            els.primary.disabled = true;
            els.primary.textContent = '启动任务';
            els.primary.className = 'btn sm start';
            els.primary.dataset.action = 'start_window';
            updateFrameDom(card.key);
            return;
        }
        var primary = primaryStatus(inst, row);
        var flags = extraFlags(inst, row, primary[0]);
        var offline = !inst.online;
        var problem = !offline && rowIsProblem(inst, row);
        var running = !!(row.running || row.role_running);
        var selected = !!row.selected;
        var busy = !!inst.busy;
        var canStart = !offline && !busy && !!row.can_start && !running;
        var canStop = !offline && !busy && !!row.can_stop;
        var statusHtml = statusParts(row);
        var prog = progressInfo(row);
        var schemeHtml = schemePanelHtml(row);
        var bottomHtml = '';
        var st = row.status || null;
        if (st && st.phase) bottomHtml = '<span class="pill phase">' + esc(st.phase) + '</span>';
        var sig = JSON.stringify([
            offline, problem, running, selected, busy, primary, flags, statusHtml,
            prog, schemeHtml, bottomHtml, canStart, canStop, row.scheme || '',
            row.scheme_tasks || null, (st && st.task) || ''
        ]);
        if (card.chromeSig === sig) {
            updateFrameDom(card.key);
            return;
        }
        card.chromeSig = sig;
        els.card.classList.toggle('offline', offline);
        els.card.classList.toggle('problem', problem);
        els.card.classList.toggle('running', running);
        els.card.classList.toggle('selected', selected);
        els.statusPill.textContent = primary[0];
        els.statusPill.className = 'pill status-pill ' + primary[1];
        if (els.selPill) els.selPill.classList.toggle('hidden', !selected);
        els.bottom.innerHTML = bottomHtml;
        els.bottom.style.display = bottomHtml ? '' : 'none';
        els.flags.innerHTML = flags.map(function (f) {
            return '<span class="flag ' + f[1] + '">' + esc(f[0]) + '</span>';
        }).join('');
        els.status.innerHTML = statusHtml;
        if (els.scheme) {
            els.scheme.innerHTML = schemeHtml;
            els.scheme.classList.toggle('hidden', !schemeHtml);
        }
        if (els.progressCap) els.progressCap.textContent = prog.caption || '今日进度';
        els.bar.style.width = prog.pct + '%';
        els.barLabel.textContent = prog.label;
        if (running) {
            els.primary.textContent = '停止任务';
            els.primary.className = 'btn sm stop';
            els.primary.dataset.action = 'stop_window';
            els.primary.disabled = !canStop;
            els.primary.title = canStop ? '停止该窗口任务' : (busy ? '操作进行中' : '无可停止的运行任务');
        } else {
            els.primary.textContent = '启动任务';
            els.primary.className = 'btn sm start';
            els.primary.dataset.action = 'start_window';
            els.primary.disabled = !canStart;
            els.primary.title = canStart ? '启动该窗口任务' : (busy ? '操作进行中' : '当前不可启动');
        }
        updateFrameDom(card.key);
    }

    function updateInstanceHeader(inst) {
        var refs = S.instanceEls.get(inst.instance_id);
        if (!refs) return;
        var rows = (inst.state && Array.isArray(inst.state.rows)) ? inst.state.rows : [];
        var running = rows.filter(function (r) { return r.running || r.role_running; }).length;
        var errs = recentErrors(inst).length;
        var meta = inst.self ? '本机入口'
            : ((inst.host || '') + ':' + (inst.http_port || ''));
        if (!inst.online) meta += (meta ? ' · ' : '') + '离线';
        refs.meta.textContent = meta;
        refs.meta.title = (inst.display_name || '') + (meta ? ' · ' + meta : '');
        // 实时推送徽章
        var liveText, liveCls, liveTitle;
        if (!inst.online) {
            liveText = '离线'; liveCls = 'live-badge live-err'; liveTitle = '实例离线';
        } else if (inst.authState !== 'paired') {
            liveText = '未授权'; liveCls = 'live-badge'; liveTitle = '尚未授权此浏览器';
        } else if (inst.stream && inst.stream.connected) {
            liveText = '实时'; liveCls = 'live-badge live-ok';
            liveTitle = 'SSE 实时推送 · 最近事件 ' + fmtClockMs(inst.stream.lastEventAt);
        } else if (inst.reachable) {
            liveText = '轮询'; liveCls = 'live-badge live-warn';
            liveTitle = '推送未连接，已降级轮询' + (inst.streamError ? '：' + inst.streamError : '');
        } else {
            liveText = '重连中'; liveCls = 'live-badge live-warn';
            liveTitle = '无法连接实例' + (inst.fetchError ? '：' + inst.fetchError : '');
        }
        refs.live.textContent = liveText;
        refs.live.className = liveCls;
        refs.live.title = liveTitle;
        if (errs) {
            refs.alert.textContent = '告警 ' + errs;
            refs.alert.classList.remove('hidden');
            refs.alert.title = '最近 10 分钟 ERROR 告警 ' + errs + ' 条';
        } else {
            refs.alert.classList.add('hidden');
        }
        if (refs.startAll) {
            var canStartAll = inst.online && inst.authState === 'paired' && !inst.busy &&
                rows.some(function (r) { return !!r.can_start; });
            refs.startAll.disabled = !canStartAll;
        }
        if (refs.stopAll) {
            var canStopAll = inst.online && inst.authState === 'paired' && !inst.busy &&
                (running > 0 || !!(inst.state && inst.state.starting));
            refs.stopAll.disabled = !canStopAll;
        }
    }

    function updateDeviceHeader(dev) {
        var refs = S.deviceEls.get(dev);
        if (!refs) return;
        var insts = [];
        visibleInstances().forEach(function (inst) {
            if ((inst.device || '未知设备') === dev) insts.push(inst);
        });
        var online = insts.filter(function (i) { return i.online; }).length;
        var windows = 0, running = 0, problems = 0, offlineWin = 0;
        insts.forEach(function (inst) {
            var rows = (inst.state && Array.isArray(inst.state.rows)) ? inst.state.rows : [];
            rows.forEach(function (row) {
                windows++;
                if (!inst.online) { offlineWin++; return; }
                if (row.running || row.role_running) running++;
                if (rowIsProblem(inst, row)) problems++;
            });
        });
        refs.meta.innerHTML = '<span>实例 <b>' + online + '/' + insts.length + '</b></span>' +
            '<span>窗口 <b>' + windows + '</b></span>' +
            '<span>运行 <b>' + running + '</b></span>';
        var alerts = [];
        if (problems) alerts.push('异常 ' + problems);
        if (offlineWin) alerts.push('离线窗口 ' + offlineWin);
        if (online < insts.length) alerts.push('离线实例 ' + (insts.length - online));
        refs.alert.innerHTML = alerts.length ? '<span class="inst-alert-badge">' + esc(alerts.join(' · ')) + '</span>' : '';
        refs.section.classList.toggle('offline', online === 0 && insts.length > 0);
    }

    function updateAllChrome() {
        S.instances.forEach(function (inst) { updateInstanceHeader(inst); });
        S.cards.forEach(function (card) { updateCardChrome(card); });
        S.deviceEls.forEach(function (_, dev) { updateDeviceHeader(dev); });
        updateSummary();
        if (S.focus) updateFocusChrome();
    }

    /* ================= 概览 / 筛选 ================= */

    function computeStats() {
        var devices = new Set();
        var totalInst = 0, online = 0, paired = 0;
        var windows = 0, running = 0, problems = 0, idle = 0, offlineWin = 0;
        visibleInstances().forEach(function (inst) {
            totalInst++;
            devices.add(inst.device || '未知设备');
            if (inst.online) online++;
            if (inst.authState === 'paired' && inst.reachable) paired++;
            var rows = (inst.state && Array.isArray(inst.state.rows)) ? inst.state.rows : [];
            rows.forEach(function (row) {
                windows++;
                if (inst.online) {
                    if (row.running || row.role_running) running++;
                    if (rowIsProblem(inst, row)) problems++;
                    if (idleMatch(row)) idle++;
                } else {
                    offlineWin++;
                }
            });
        });
        return {
            devices: devices.size, totalInst: totalInst, online: online, paired: paired,
            windows: windows, running: running, problems: problems, idle: idle,
            offlineWin: offlineWin
        };
    }

    function updateSummary() {
        var st = computeStats();
        var counts = {
            all: st.windows, problem: st.problems, running: st.running,
            idle: st.idle, offline: st.offlineWin
        };
        elFilterChips.querySelectorAll('[data-filter]').forEach(function (btn) {
            var key = btn.dataset.filter;
            var cnt = btn.querySelector('.cnt');
            if (cnt) cnt.textContent = String(counts[key] || 0);
            btn.setAttribute('aria-pressed', key === S.filter ? 'true' : 'false');
        });

        // 实时状态胶囊
        var pairedOnline = 0, connected = 0, unpaired = 0;
        visibleInstances().forEach(function (inst) {
            if (!inst.online) return;
            if (inst.authState === 'paired') {
                pairedOnline++;
                if (inst.stream && inst.stream.connected) connected++;
            } else {
                unpaired++;
            }
        });
        var liveText, liveCls;
        if (!S.instances.size) {
            liveText = '等待发现'; liveCls = 'live-pill';
        } else if (pairedOnline === 0) {
            liveText = unpaired ? ('未授权 ' + unpaired + ' 实例') : '无在线实例';
            liveCls = 'live-pill' + (unpaired ? ' live-warn' : '');
        } else if (connected === pairedOnline) {
            liveText = '实时推送 ' + connected + '/' + pairedOnline;
            liveCls = 'live-pill live-ok';
        } else if (connected > 0) {
            liveText = '实时 ' + connected + '/' + pairedOnline + ' · 重连中';
            liveCls = 'live-pill live-warn';
        } else {
            liveText = '降级轮询 · ' + pairedOnline + ' 实例';
            liveCls = 'live-pill live-warn';
        }
        elLivePill.className = liveCls;
        elLiveText.textContent = liveText;
        elBrandSub.textContent = 'LAN CONSOLE · 设备 ' + st.devices +
            ' · 实例在线 ' + st.online + '/' + st.totalInst;
        elLastEvent.textContent = '状态更新 ' + (S.updatedAt ? fmtClockMs(S.updatedAt) : '—');

        // 告警条：最近 ERROR + 离线实例
        var errs = [];
        var offlineNames = [];
        visibleInstances().forEach(function (inst) {
            if (!inst.online) offlineNames.push(inst.display_name);
            recentErrors(inst).forEach(function (e) {
                errs.push({ t: e.t, text: e.text, inst: inst.display_name });
            });
        });
        errs.sort(function (a, b) { return (b.t || 0) - (a.t || 0); });
        if (errs.length || offlineNames.length) {
            var lines = [];
            errs.slice(0, 3).forEach(function (e) {
                lines.push('<div class="alert-line"><b>ERROR</b> [' + esc(e.inst) + ' ' +
                    esc(fmtClock(e.t || 0)) + '] ' + esc(e.text) + '</div>');
            });
            if (offlineNames.length) {
                lines.push('<div class="alert-line"><b>离线</b> ' + esc(offlineNames.join('、')) + '</div>');
            }
            elAlertInner.innerHTML = lines.join('');
            elAlertBar.classList.remove('hidden');
        } else {
            elAlertBar.classList.add('hidden');
        }
    }

    function applyFilters(schedule) {
        var q = S.query.trim().toLowerCase();
        var shown = 0;
        var total = S.cards.size;
        var instWithCards = new Set();
        S.cards.forEach(function (card, key) {
            instWithCards.add(card.instId);
            var fr = S.frames.get(key);
            var inst = fr ? S.instances.get(fr.instId) : null;
            var target = fr ? findWindow(fr.instId, fr.roleId, fr.hwnd) : null;
            var row = target && target.row;
            var ok = !!(inst && row && filterMatch(inst, row, key));
            card.els.card.classList.toggle('filtered', !ok);
            if (ok) shown++;
        });
        // 实例块（含占位）与设备块显隐
        S.instanceEls.forEach(function (refs, instId) {
            var inst = S.instances.get(instId);
            if (!inst) { refs.block.classList.add('filtered'); return; }
            if (instWithCards.has(instId)) {
                var any = Array.from(refs.block.querySelectorAll('.win-card')).some(function (el) {
                    return !el.classList.contains('filtered');
                });
                refs.block.classList.toggle('filtered', !any);
            } else {
                var hay = [inst.display_name, inst.device, inst.instance_id, inst.host].join(' ').toLowerCase();
                var qOk = !q || hay.indexOf(q) >= 0;
                var fOk = S.filter === 'all' ||
                    (S.filter === 'offline' && !inst.online) ||
                    (S.filter === 'problem' && inst.online && recentErrors(inst).length > 0);
                refs.block.classList.toggle('filtered', !(qOk && fOk));
            }
        });
        S.deviceEls.forEach(function (refs) {
            var any = Array.from(refs.section.querySelectorAll('.instance-block')).some(function (b) {
                return !b.classList.contains('filtered');
            });
            refs.section.classList.toggle('filtered', !any);
        });
        elVisibleCount.textContent = '显示 ' + shown + ' / ' + total;
        if (schedule && !S.observer) {
            S.cards.forEach(function (card) {
                if (isCardShown(card.key)) requestStaticFrame(card.key);
            });
        }
    }

    function toggleDevice(dev) {
        var refs = S.deviceEls.get(dev);
        if (!refs) return;
        var collapsed = !S.collapsedDevices.has(dev);
        if (collapsed) S.collapsedDevices.add(dev); else S.collapsedDevices.delete(dev);
        writeJson('lan_collapsed_devices', Array.from(S.collapsedDevices));
        refs.section.classList.toggle('collapsed', collapsed);
        var btn = refs.section.querySelector('.collapse-btn');
        if (btn) btn.setAttribute('aria-expanded', collapsed ? 'false' : 'true');
        abortFramesForHidden();
        if (!S.observer) {
            S.cards.forEach(function (card) {
                if (isCardShown(card.key)) requestStaticFrame(card.key);
            });
        }
    }

    /* ================= 主渲染 ================= */

    function scheduleRender() {
        if (S.renderQueued) return;
        S.renderQueued = true;
        setTimeout(function () {
            S.renderQueued = false;
            render(false);
        }, 60);
    }

    function render(force) {
        var list = visibleInstances();
        updateSummary();
        if (!list.length) {
            elEmpty.classList.remove('hidden');
            elEmpty.textContent = S.instances.size ? '暂无可显示的实例' : '正在发现局域网内的程序实例…';
            if (S.layoutSig !== 'EMPTY') {
                S.layoutSig = 'EMPTY';
                S.cards.clear();
                S.deviceEls.clear();
                S.instanceEls.clear();
                cleanupFrames();
                elLayout.innerHTML = '';
            }
            if (S.focus) updateFocusChrome();
            return;
        }
        elEmpty.classList.add('hidden');
        var sig = layoutSignature(list);
        var rebuilt = false;
        if (force || sig !== S.layoutSig) {
            S.layoutSig = sig;
            buildLayout(list);
            applyFilters(false);
            rebuilt = true;
        } else {
            updateAllChrome();
            if (S.filter !== 'all' || S.query.trim()) applyFilters(false);
        }
        if (S.focus) updateFocusChrome();
    }

    /* ================= 主页面预览：静图一帧 + 悬停实时视频流 ================= */

    function updatePreviewStatus() {
        if (!elPreviewState) return;
        var total = S.cards.size;
        var loaded = 0;
        S.frames.forEach(function (fr) { if (fr.updatedAt) loaded++; });
        var frHover = S.hoverKey ? S.frames.get(S.hoverKey) : null;
        var streaming = !!(frHover && frHover.live);
        var tail = !S.hoverLive ? '悬停实时 已关'
            : (streaming ? '悬停实时中 ' + S.liveFps + 'fps' : '悬停实时 ' + S.liveFps + 'fps');
        elPreviewState.textContent = '静图 ' + loaded + '/' + total + ' · ' + tail;
    }

    function isCardShown(key) {
        var card = S.cards.get(key);
        if (!card) return false;
        var el = card.els.card;
        if (!el || el.classList.contains('filtered')) return false;
        return el.offsetParent !== null;
    }

    function isFrameFetchable(fr) {
        var inst = S.instances.get(fr.instId);
        if (!inst || !inst.online || inst.authState !== 'paired' || !inst.reachable) return false;
        return !!getToken(fr.instId) && isCardShown(fr.key);
    }

    function swapFrameUrl(fr, newUrl) {
        var old = fr.url;
        fr.url = newUrl;
        updateFrameDom(fr.key);
        if (old && old !== newUrl) {
            setTimeout(function () {
                try { URL.revokeObjectURL(old); } catch (e) {}
            }, 1200);
        }
    }

    /* ---- 静图懒加载（IntersectionObserver -> 限并发队列） ---- */

    function framePlanFor(fr) {
        var target = findWindow(fr.instId, fr.roleId, fr.hwnd);
        var rows = (target && target.inst && target.inst.state &&
            Array.isArray(target.inst.state.rows)) ? target.inst.state.rows : [];
        return cardGridPlan(rows.length || 1);
    }

    function requestStaticFrame(key, force) {
        var fr = S.frames.get(key);
        if (!fr || fr.live) return;
        if (!isFrameFetchable(fr)) return;
        var spec = framePlanFor(fr);
        var sameSpec = (fr.frameW === spec.w && fr.frameQ === spec.q);
        if (!force && sameSpec && (fr.url || fr.staticRequested)) return;
        if (fr.controller) { try { fr.controller.abort(); } catch (e) {} fr.controller = null; fr.loading = false; }
        fr.staticRequested = true;
        if (S.staticQueue.indexOf(fr) < 0) S.staticQueue.push(fr);
        pumpStaticQueue();
    }

    function pumpStaticQueue() {
        while (S.staticActive < 2 && S.staticQueue.length) {
            var idx = -1;
            for (var i = 0; i < S.staticQueue.length; i++) {
                if (!S.staticActiveInst.has(S.staticQueue[i].instId)) { idx = i; break; }
            }
            if (idx < 0) break;
            var fr = S.staticQueue.splice(idx, 1)[0];
            if (fr.live || !isFrameFetchable(fr)) {
                fr.staticRequested = false;
                continue;
            }
            S.staticActive++;
            S.staticActiveInst.add(fr.instId);
            (function (f) {
                function done() {
                    S.staticActive--;
                    S.staticActiveInst.delete(f.instId);
                    pumpStaticQueue();
                }
                fetchStaticFrame(f).then(done, done);
            })(fr);
        }
    }

    function fetchStaticFrame(fr) {
        if (!isFrameFetchable(fr) || fr.live) {
            fr.staticRequested = false;
            return Promise.resolve();
        }
        var inst = S.instances.get(fr.instId);
        var token = getToken(fr.instId);
        if (!token) return Promise.resolve();
        var ctrl = new AbortController();
        fr.controller = ctrl;
        fr.loading = true;
        var timedOut = false;
        var timeout = setTimeout(function () {
            timedOut = true;
            try { ctrl.abort(); } catch (e) {}
        }, FRAME_TIMEOUT_MS);
        var spec = framePlanFor(fr);
        var url = instBase(inst) + '/api/frame?role=' + encodeURIComponent(fr.roleId) +
            (fr.hwnd ? '&hwnd=' + encodeURIComponent(fr.hwnd) : '') +
            '&w=' + spec.w + '&q=' + spec.q + '&_=' + Date.now();
        return fetch(url, {
            headers: authHeaders(token), cache: 'no-store', signal: ctrl.signal
        }).then(function (resp) {
            if (resp.status === 401) { handleAuthLost(inst); return null; }
            var ctype = resp.headers.get('Content-Type') || '';
            if (resp.ok && ctype.indexOf('image/') === 0) {
                return resp.blob().then(function (blob) {
                    if (fr.live) return;
                    var newUrl = URL.createObjectURL(blob);
                    fr.updatedAt = Date.now();
                    fr.error = '';
                    fr.errorFatal = false;
                    fr.staticRequested = true;
                    fr.frameW = spec.w;
                    fr.frameQ = spec.q;
                    swapFrameUrl(fr, newUrl);
                });
            }
            return resp.json().then(function (data) {
                fr.error = frameErrorText(data);
                fr.errorFatal = !fr.url;
                fr.staticRequested = false;
            }, function () {
                fr.error = '预览失败（HTTP ' + resp.status + '）';
                fr.errorFatal = !fr.url;
                fr.staticRequested = false;
            });
        }).catch(function (err) {
            if (timedOut) {
                fr.error = '预览超时';
                fr.errorFatal = !fr.url;
                fr.staticRequested = false;
            } else if (err && err.name === 'AbortError') {
                fr.staticRequested = false;
            } else {
                fr.error = '无法连接：' + ((err && err.message) || '网络错误');
                fr.errorFatal = !fr.url;
                fr.staticRequested = false;
            }
        }).then(function () {
            clearTimeout(timeout);
            fr.loading = false;
            if (fr.controller === ctrl) fr.controller = null;
            updateFrameDom(fr.key);
            updatePreviewStatus();
        });
    }

    function onCardIntersect(entries) {
        entries.forEach(function (entry) {
            var key = entry.target && entry.target.dataset ? entry.target.dataset.key : '';
            if (!key) return;
            var fr = S.frames.get(key);
            if (!fr) return;
            fr.intersecting = entry.isIntersecting;
            if (entry.isIntersecting) {
                requestStaticFrame(key);
            } else if (fr.live) {
                stopLive(fr, false);
            }
        });
    }

    function refreshStaticFrames() {
        var vh = window.innerHeight || document.documentElement.clientHeight;
        var vw = window.innerWidth || document.documentElement.clientWidth;
        S.cards.forEach(function (card) {
            var fr = S.frames.get(card.key);
            if (!fr || fr.live || fr.loading || !isFrameFetchable(fr)) return;
            var r = card.els.card.getBoundingClientRect();
            if (r.bottom < -80 || r.top > vh + 120 || r.right < 0 || r.left > vw + 80) return;
            fr.staticRequested = false;
            fr.error = '';
            fr.errorFatal = false;
            requestStaticFrame(fr.key, true);
        });
        updatePreviewStatus();
    }

    /* ---- 悬停实时视频流（/api/live 长度前缀 JPEG 帧） ---- */

    function concatBytes(a, b) {
        if (!a || !a.length) return b;
        var out = new Uint8Array(a.length + b.length);
        out.set(a); out.set(b, a.length);
        return out;
    }

    function setHoverLive(on) {
        S.hoverLive = !!on;
        try { localStorage.setItem('lan_hover_live', S.hoverLive ? '1' : '0'); } catch (e) {}
        elHoverLive.setAttribute('aria-pressed', S.hoverLive ? 'true' : 'false');
        elHoverLive.classList.toggle('active', S.hoverLive);
        elHoverLiveText.textContent = S.hoverLive ? '悬停实时：开' : '悬停实时：关';
        if (!S.hoverLive && S.hoverKey) {
            var fr = S.frames.get(S.hoverKey);
            if (fr) stopLive(fr, true);
        }
        updatePreviewStatus();
    }

    function setHoverKey(key) {
        if (S.hoverKey === key) return;
        var old = S.hoverKey;
        S.hoverKey = key || '';
        if (old) {
            var of = S.frames.get(old);
            if (of) stopLive(of, true);
        }
        if (S.hoverKey && S.hoverLive) startLive(S.hoverKey);
        updatePreviewStatus();
    }

    function startLive(key) {
        var fr = S.frames.get(key);
        if (!fr || fr.live) return;
        var inst = S.instances.get(fr.instId);
        if (!inst || !inst.online || inst.authState !== 'paired' || !inst.reachable) return;
        var token = getToken(fr.instId);
        if (!token || !isCardShown(key)) return;
        if (fr.controller) { try { fr.controller.abort(); } catch (e) {} }
        var gen = (fr.liveGen = (fr.liveGen || 0) + 1);
        var ctrl = new AbortController();
        var plan = framePlanFor(fr);
        var liveW = Math.min(960, plan.liveW || LIVE_W);
        var liveQ = plan.liveQ || LIVE_Q;
        var canvas = null;
        var cardLive = S.cards.get(key);
        if (cardLive && typeof createImageBitmap === 'function') {
            canvas = document.createElement('canvas');
            canvas.width = liveW;
            canvas.height = Math.max(1, Math.round(liveW * 831 / 1378));
            canvas.className = 'live-canvas hidden';
            canvas.setAttribute('aria-hidden', 'true');
            if (cardLive.els.thumb) cardLive.els.thumb.appendChild(canvas);
        }
        var live = {
            gen: gen, ctrl: ctrl, active: true, lastFrameAt: 0, lastError: '',
            canvas: canvas, ctx: null, pending: null, drawing: false,
            lastPayload: null, usedCanvas: !!canvas
        };
        fr.live = live;
        fr.error = '';
        fr.errorFatal = false;
        updateFrameDom(key);
        var url = instBase(inst) + '/api/live?role=' + encodeURIComponent(fr.roleId) +
            (fr.hwnd ? '&hwnd=' + encodeURIComponent(fr.hwnd) : '') +
            '&w=' + liveW + '&q=' + liveQ + '&fps=' + S.liveFps + '&_=' + Date.now();
        fetch(url, {
            headers: authHeaders(token), cache: 'no-store', signal: ctrl.signal
        }).then(function (resp) {
            if (!fr.live || fr.live !== live || fr.liveGen !== gen) return null;
            if (resp.status === 401) { handleAuthLost(inst); return null; }
            var ctype = resp.headers.get('Content-Type') || '';
            if (!resp.ok || !resp.body || ctype.indexOf('application/x-zju-frames') !== 0) {
                throw new Error('实时流失败（HTTP ' + resp.status + '）');
            }
            var reader = resp.body.getReader();
            var acc = new Uint8Array(0);
            function pump() {
                return reader.read().then(function (res) {
                    if (!fr.live || fr.live !== live || fr.liveGen !== gen) return null;
                    if (res.done) throw new Error('实时流已关闭');
                    acc = concatBytes(acc, res.value);
                    while (acc.length >= 5) {
                        var kind = acc[0];
                        var len = ((acc[1] << 24) | (acc[2] << 16) | (acc[3] << 8) | acc[4]) >>> 0;
                        if (len > 4 * 1024 * 1024) throw new Error('帧数据异常');
                        if (acc.length < 5 + len) break;
                        var payload = acc.subarray(5, 5 + len);
                        acc = acc.slice(5 + len);
                        handleLiveFrame(fr, live, gen, kind, payload);
                        if (!fr.live || fr.live !== live || fr.liveGen !== gen) return null;
                    }
                    return pump();
                });
            }
            return pump();
        }).catch(function (err) {
            if (!fr.live || fr.live !== live || fr.liveGen !== gen) return;
            if (err && err.name === 'AbortError') return;
            fr.error = '实时预览中断：' + ((err && err.message) || '连接断开');
            fr.errorFatal = !fr.url;
            stopLive(fr, false);
            updateFrameDom(fr.key);
        });
    }

    function handleLiveFrame(fr, live, gen, kind, payload) {
        if (!fr.live || fr.live !== live || fr.liveGen !== gen) return;
        if (kind === 1) {
            // 只保留最新帧：解码/绘制落后时丢弃中间帧，保持实时不积压
            live.pending = payload;
            if (!live.drawing) drawLiveNext(fr, live);
        } else if (kind === 2) {
            try {
                var data = JSON.parse(new TextDecoder('utf-8').decode(payload));
                live.lastError = frameErrorText(data);
                fr.error = live.lastError;
                fr.errorFatal = !fr.url && !live.lastFrameAt;
                updateFrameDom(fr.key);
            } catch (e) {}
        }
    }

    function drawLiveNext(fr, live) {
        if (!fr.live || fr.live !== live || !live.pending) return;
        var payload = live.pending;
        live.pending = null;
        live.drawing = true;
        if (live.usedCanvas && live.canvas) {
            var blob = new Blob([payload], { type: 'image/jpeg' });
            createImageBitmap(blob).then(function (bitmap) {
                try {
                    if (!fr.live || fr.live !== live || !live.canvas) return;
                    if (!live.ctx) live.ctx = live.canvas.getContext('2d');
                    if (!live.ctx) return;
                    live.ctx.drawImage(bitmap, 0, 0, live.canvas.width, live.canvas.height);
                    live.canvas.classList.remove('hidden');
                    live.lastPayload = payload;
                    live.lastFrameAt = Date.now();
                    fr.updatedAt = live.lastFrameAt;
                    fr.error = '';
                    fr.errorFatal = false;
                    fr.staticRequested = true;
                    updateFrameDom(fr.key);
                } finally {
                    if (bitmap && bitmap.close) bitmap.close();
                }
            }).catch(function () {}).then(function () {
                live.drawing = false;
                if (fr.live && fr.live === live && live.pending) drawLiveNext(fr, live);
            });
        } else {
            // 兜底：无 createImageBitmap 时退回 objectURL 贴图
            var url = URL.createObjectURL(new Blob([payload], { type: 'image/jpeg' }));
            live.lastPayload = payload;
            live.lastFrameAt = Date.now();
            live.lastError = '';
            fr.updatedAt = live.lastFrameAt;
            fr.error = '';
            fr.errorFatal = false;
            fr.staticRequested = true;
            swapFrameUrl(fr, url);
            live.drawing = false;
            if (fr.live && fr.live === live && live.pending) drawLiveNext(fr, live);
        }
    }

    function destroyLiveCanvas(live) {
        if (live && live.canvas && live.canvas.parentNode) {
            live.canvas.parentNode.removeChild(live.canvas);
        }
        if (live) { live.canvas = null; live.ctx = null; live.pending = null; }
    }

    function stopLive(fr, ensureStatic) {
        var live = fr.live;
        if (!live) return;
        fr.live = null;
        fr.liveGen = (fr.liveGen || 0) + 1;
        if (live.ctrl) { try { live.ctrl.abort(); } catch (e) {} }
        if (live.usedCanvas && live.lastPayload && live.lastPayload.length) {
            // 断流后保留最后一帧作为静图
            var url = URL.createObjectURL(new Blob([live.lastPayload], { type: 'image/jpeg' }));
            fr.updatedAt = live.lastFrameAt || Date.now();
            fr.error = '';
            fr.errorFatal = false;
            fr.staticRequested = true;
            swapFrameUrl(fr, url);
        }
        destroyLiveCanvas(live);
        updateFrameDom(fr.key);
        if (ensureStatic && !fr.url) {
            fr.staticRequested = false;
            requestStaticFrame(fr.key);
        }
        updatePreviewStatus();
    }

    function abortFramesForInstance(instId) {
        S.frames.forEach(function (fr) {
            if (fr.instId !== instId) return;
            if (fr.live) stopLive(fr, false);
            if (fr.controller) { try { fr.controller.abort(); } catch (e) {} }
        });
    }

    function abortFramesForHidden() {
        S.frames.forEach(function (fr) {
            if (fr.live && !isCardShown(fr.key)) stopLive(fr, false);
            if (fr.controller && !isFrameFetchable(fr)) {
                try { fr.controller.abort(); } catch (e) {}
            }
        });
    }

    function abortAllFrameFetches() {
        S.frames.forEach(function (fr) {
            if (fr.live) stopLive(fr, false);
            if (fr.controller) { try { fr.controller.abort(); } catch (e) {} }
        });
    }

    /* ================= 详情弹窗（聚焦实时预览） ================= */

    function normalizeLiveFps(v) {
        var n = parseInt(v, 10);
        return LIVE_FPS_OPTIONS.indexOf(n) >= 0 ? n : LIVE_FPS;
    }

    function loadLiveFps() {
        try {
            return normalizeLiveFps(localStorage.getItem('lan_live_fps') || '');
        } catch (e) { return LIVE_FPS; }
    }

    function applyLiveFpsToSelects() {
        if (elLiveFps) elLiveFps.value = String(S.liveFps);
        if (elFocusFps) elFocusFps.value = String(S.liveFps);
    }

    function setLiveFps(value) {
        var next = normalizeLiveFps(value);
        var changed = next !== S.liveFps;
        S.liveFps = next;
        try { localStorage.setItem('lan_live_fps', String(next)); } catch (e) {}
        applyLiveFpsToSelects();
        updatePreviewStatus();
        if (!changed) return;
        // 已打开的悬停实时流按新帧率重连（保留当前画面直到新帧到达）
        if (S.hoverKey && S.hoverLive) {
            var fr = S.frames.get(S.hoverKey);
            if (fr && fr.live) {
                stopLive(fr, false);
                startLive(S.hoverKey);
            }
        }
        if (S.focus) restartFocusStream();
    }

    function showFocusOverlay(text, soft) {
        if (!text) {
            elFocusOverlay.textContent = '';
            elFocusOverlay.className = 'thumb-overlay hidden';
            return;
        }
        elFocusOverlay.textContent = text;
        elFocusOverlay.className = 'thumb-overlay' + (soft ? ' soft' : '');
    }

    function openFocus(key) {
        var fr = S.frames.get(key);
        if (!fr) return;
        setHoverKey('');
        closeFocus();
        S.focus = {
            key: key, instId: fr.instId, roleId: fr.roleId, hwnd: fr.hwnd,
            label: fr.label, gen: 0, live: null, retryTimer: null,
            hasFrame: false, imgUrl: '', error: '',
            titleHtml: '', subText: '', chipsSig: '', actionsSig: '', progressSig: '',
            schemePending: '', schemeOptionsSig: '', schemeTasksSig: '',
            schemeForceValue: false
        };
        initFocusSchemeDom();
        applyLiveFpsToSelects();
        if (elFocusImg) {
            elFocusImg.removeAttribute('src');
            elFocusImg.classList.remove('hidden');
            elFocusImg.classList.add('dim');
        }
        if (elFocusCanvas) {
            elFocusCanvas.width = FOCUS_W;
            elFocusCanvas.height = Math.max(1, Math.round(FOCUS_W * 831 / 1378));
            elFocusCanvas.classList.add('hidden');
        }
        showFocusOverlay('正在连接实时预览…', false);
        elFocusModal.classList.remove('hidden');
        updateFocusChrome();
        startFocusStream();
    }

    function closeFocus() {
        if (!S.focus) return;
        stopFocusStream();
        var f = S.focus;
        if (f.imgUrl) { try { URL.revokeObjectURL(f.imgUrl); } catch (e) {} }
        S.focus = null;
        elFocusModal.classList.add('hidden');
        if (elFocusCanvas) elFocusCanvas.classList.add('hidden');
        if (elFocusScheme) elFocusScheme.innerHTML = '';
        showFocusOverlay('', false);
    }

    function initFocusSchemeDom() {
        if (!elFocusScheme) return;
        elFocusScheme.innerHTML =
            '<div class="focus-scheme-box hidden">' +
                '<span class="scheme-cap">方案</span>' +
                '<select class="sel" id="focus-scheme" aria-label="切换配置方案"></select>' +
                '<span class="scheme-name focus-scheme-static hidden"></span>' +
                '<span class="muted focus-scheme-hint hidden">设为当前窗口后可切换</span>' +
                '<div class="scheme-tasks hidden" data-role="tasks"></div>' +
            '</div>';
    }

    function focusSchemePlanText(inst, name, row) {
        var plans = (inst.schemes && inst.schemes.tasks && typeof inst.schemes.tasks === 'object')
            ? inst.schemes.tasks : {};
        var plan = Array.isArray(plans[name]) ? plans[name]
            : (name === row.scheme ? row.scheme_tasks : null);
        return schemeTaskList(plan).map(function (t) {
            var parts = schemeTaskParts(t);
            return parts.mode + (parts.count === '持续' ? '（持续）' : parts.count);
        }).join(' / ');
    }

    function updateFocusSchemeBox(inst, row, running, offline, busy, st) {
        var f = S.focus;
        if (!f || !elFocusScheme) return;
        var box = elFocusScheme.querySelector('.focus-scheme-box');
        if (!box) return;
        if (!inst || !row) {
            box.classList.add('hidden');
            return;
        }
        box.classList.remove('hidden');
        var select = elFocusScheme.querySelector('#focus-scheme');
        var staticName = elFocusScheme.querySelector('.focus-scheme-static');
        var hint = elFocusScheme.querySelector('.focus-scheme-hint');
        var tasksEl = elFocusScheme.querySelector('[data-role="tasks"]');
        var schemes = (inst.schemes && Array.isArray(inst.schemes.names))
            ? inst.schemes.names.slice() : [];
        var canSwitch = !!(row.selected && schemes.length);
        var active = (inst.schemes && inst.schemes.active) || row.scheme || '';
        var locked = running || offline || busy || !inst.reachable;
        var optDefs = schemes.map(function (n) {
            return { name: n, plan: focusSchemePlanText(inst, n, row) };
        });
        var optSig = JSON.stringify([canSwitch, optDefs]);
        var selectFocused = document.activeElement === select;
        if (f.schemeOptionsSig !== optSig && !selectFocused) {
            // 下拉聚焦/展开期间不重建 option，避免打断用户选择
            f.schemeOptionsSig = optSig;
            select.innerHTML = optDefs.map(function (o) {
                return '<option value="' + esc(o.name) + '"' +
                    (o.plan ? ' title="' + esc(o.plan) + '"' : '') + '>' +
                    esc(o.name) + (o.plan ? ' · ' + esc(o.plan) : '') + '</option>';
            }).join('');
        }
        select.classList.toggle('hidden', !canSwitch);
        if (canSwitch) {
            var want = f.schemePending || active;
            if ((!selectFocused && select.value !== want) || f.schemeForceValue) {
                var has = Array.prototype.some.call(select.options, function (o) {
                    return o.value === want;
                });
                if (has) select.value = want;
                f.schemeForceValue = false;
            }
            select.disabled = locked || !!f.schemePending;
            select.title = f.schemePending ? ('正在切换方案：' + f.schemePending)
                : (locked ? '任务运行中或当前不可切换方案' : '切换该窗口的配置方案');
        } else {
            f.schemeForceValue = false;
            select.disabled = true;
            select.title = '仅当前选中的窗口可切换方案';
        }
        staticName.classList.toggle('hidden', canSwitch);
        hint.classList.toggle('hidden', canSwitch || !!row.selected);
        if (!canSwitch) staticName.textContent = row.scheme || '默认';
        var activeTaskMode = (running && st && st.task) ? String(st.task) : '';
        var chipTasks = row.scheme_tasks;
        if (f.schemePending) {
            var plans = (inst.schemes && inst.schemes.tasks) || {};
            if (Array.isArray(plans[f.schemePending])) chipTasks = plans[f.schemePending];
        }
        var hasTasks = Array.isArray(chipTasks);
        var chipSig = JSON.stringify([
            f.schemePending || row.scheme || '', hasTasks, chipTasks || null,
            activeTaskMode, (row.progress && row.progress.per_task) || null
        ]);
        if (f.schemeTasksSig !== chipSig) {
            f.schemeTasksSig = chipSig;
            tasksEl.innerHTML = hasTasks ? schemeTasksHtml(row, chipTasks, activeTaskMode) : '';
            tasksEl.classList.toggle('hidden', !hasTasks);
        }
    }

    function updateFocusChrome() {
        if (!S.focus) return;
        var f = S.focus;
        var target = findWindow(f.instId, f.roleId, f.hwnd);
        var inst = target && target.inst;
        var row = target && target.row;
        if (!inst) {
            stopFocusStream();
            var gone = cardIdentity(null, f.roleId);
            var goneName = gone.name || f.label || f.roleId;
            if (elFocusTitle.textContent !== goneName) elFocusTitle.textContent = goneName;
            elFocusTitle.title = goneName;
            if (elFocusSub.textContent) elFocusSub.textContent = '';
            if (elFocusChips.innerHTML) elFocusChips.innerHTML = '';
            if (elFocusActions.innerHTML) elFocusActions.innerHTML = '';
            if (elFocusProgress.innerHTML) elFocusProgress.innerHTML = '';
            f.titleHtml = ''; f.subText = ''; f.chipsSig = '';
            f.actionsSig = ''; f.progressSig = '';
            updateFocusSchemeBox(null, null, false, false, false, null);
            showFocusOverlay('实例已不存在', f.hasFrame);
            return;
        }
        var ident = row ? cardIdentity(row, f.roleId) : cardIdentity(null, f.roleId);
        var roleName = ident.name || f.label || f.roleId;
        var titleHtml = (ident.server ?
            '<span class="server-badge">' + ICON_PIN + '<span>' +
            esc(ident.server) + '</span></span>' : '') +
            '<span class="focus-role-name">' + esc(roleName) + '</span>';
        if (f.titleHtml !== titleHtml) {
            f.titleHtml = titleHtml;
            elFocusTitle.innerHTML = titleHtml;
        }
        elFocusTitle.title = (ident.server ? ident.server + ' · ' : '') + roleName;
        var subParts = [];
        if (inst.display_name) subParts.push(inst.display_name);
        if (inst.device) subParts.push(inst.device);
        subParts.push('角色ID ' + f.roleId);
        subParts.push(inst.self ? '本机入口' : ((inst.host || '') + ':' + (inst.http_port || '')));
        var subText = subParts.join(' · ');
        if (f.subText !== subText) {
            f.subText = subText;
            elFocusSub.textContent = subText;
        }

        if (!row) {
            stopFocusStream();
            showFocusOverlay('窗口已关闭或状态尚未同步', f.hasFrame);
        } else if (!inst.online) {
            stopFocusStream();
            showFocusOverlay('实例离线，等待恢复…', f.hasFrame);
        } else if (inst.authState !== 'paired' || !getToken(f.instId)) {
            stopFocusStream();
            showFocusOverlay('尚未授权该实例', f.hasFrame);
        } else if (!inst.reachable) {
            stopFocusStream();
            showFocusOverlay('实例暂不可达…', f.hasFrame);
        } else if (!f.live && !f.retryTimer && document.visibilityState !== 'hidden') {
            startFocusStream();
        }

        if (!row) {
            updateFocusSchemeBox(inst, null, false, !inst.online, false, null);
            var closedChips = '<span class="chip-chip">窗口已关闭或状态尚未同步</span>';
            if (f.chipsSig !== closedChips) {
                f.chipsSig = closedChips;
                elFocusChips.innerHTML = closedChips;
            }
            if (f.actionsSig !== '') {
                f.actionsSig = '';
                elFocusActions.innerHTML = '';
            }
            if (f.progressSig !== '') {
                f.progressSig = '';
                elFocusProgress.innerHTML = '';
            }
            return;
        }
        var primary = primaryStatus(inst, row);
        var flags = extraFlags(inst, row, primary[0]);
        var chips = [];
        chips.push('<span class="chip-chip ' + primary[1] + '">' + esc(primary[0]) + '</span>');
        flags.forEach(function (fl) {
            var cls = fl[1] === 'err' ? 'err' : (fl[1] === 'warn' ? 'warn' : (fl[1] === 'run' ? 'run' : ''));
            chips.push('<span class="chip-chip ' + cls + '">' + esc(fl[0]) + '</span>');
        });
        var st = row.status || null;
        if (st) {
            if (st.phase) chips.push('<span class="chip-chip run">阶段 <b>' + esc(st.phase) + '</b></span>');
            if (st.task) chips.push('<span class="chip-chip">任务 <b>' + esc(st.task) + '</b></span>');
            if (st.progress) chips.push('<span class="chip-chip">进度 <b>' + esc(st.progress) + '</b></span>');
            if (st.battle) chips.push('<span class="chip-chip">战斗 <b>' + esc(st.battle) + '</b></span>');
            if (st.bars) chips.push('<span class="chip-chip">血蓝 <b>' + esc(st.bars) + '</b></span>');
            if (st.team) chips.push('<span class="chip-chip">队伍 <b>' + esc(st.team) + '</b></span>');
            if (st.name) chips.push('<span class="chip-chip">角色 <b>' + esc(st.name) + '</b></span>');
        }
        var chipsHtml = chips.join('');
        if (f.chipsSig !== chipsHtml) {
            f.chipsSig = chipsHtml;
            elFocusChips.innerHTML = chipsHtml;
        }

        var offline = !inst.online;
        var busy = !!inst.busy;
        var running = !!(row.running || row.role_running);
        var dis = (offline || busy || !inst.reachable) ? ' disabled' : '';
        var actions = '';
        if (running) {
            actions += '<button class="btn sm danger" type="button" data-focus-act="stop_window"' +
                (dis || !row.can_stop ? ' disabled' : '') + '>停止任务</button>';
        } else {
            actions += '<button class="btn sm primary" type="button" data-focus-act="start_window"' +
                (dis || !row.can_start ? ' disabled' : '') + '>启动任务</button>';
        }
        actions += '<button class="btn sm" type="button" data-focus-act="select_window"' + dis + '>' +
            (row.selected ? '已是当前窗口' : '设为当前窗口') + '</button>';
        actions += '<button class="btn sm" type="button" data-focus-act="logs">查看日志</button>';
        if (f.actionsSig !== actions) {
            f.actionsSig = actions;
            elFocusActions.innerHTML = actions;
        }
        updateFocusSchemeBox(inst, row, running, offline, busy, st);

        var p = row.progress || null;
        var progressHtml;
        if (!p) {
            progressHtml = '<div class="muted">暂无今日进度数据。</div>';
        } else {
            var pct = Math.max(0, Math.min(100, Number(p.percent) || 0));
            progressHtml = '<div class="muted">今日进度 ' + esc(p.done || 0) + '/' + esc(p.total || 0) +
                '（' + esc(p.percent || 0) + '%）</div>' +
                '<div class="bar" style="margin-top:4px"><i style="width:' + pct + '%"></i></div>';
            var per = p.per_task || {};
            var keys = Object.keys(per);
            if (keys.length) {
                progressHtml += '<div class="progress-list">' + keys.map(function (k) {
                    var t = per[k] || {};
                    var tp = Math.max(0, Math.min(100, t.percent || 0));
                    return '<div class="progress-item"><span class="p-name">' + esc(k) + '</span>' +
                        '<div class="bar"><i style="width:' + tp + '%"></i></div>' +
                        '<span class="p-val">' + esc(t.done || 0) + '/' + esc(t.count || 0) + '</span></div>';
                }).join('') + '</div>';
            }
        }
        if (f.progressSig !== progressHtml) {
            f.progressSig = progressHtml;
            elFocusProgress.innerHTML = progressHtml;
        }
    }

    function stopFocusStream() {
        var f = S.focus;
        if (!f) return;
        f.gen++;
        if (f.retryTimer) { clearTimeout(f.retryTimer); f.retryTimer = null; }
        var live = f.live;
        f.live = null;
        if (live) {
            live.active = false;
            live.pending = null;
            if (live.ctrl) { try { live.ctrl.abort(); } catch (e) {} }
        }
    }

    function restartFocusStream() {
        if (!S.focus) return;
        stopFocusStream();
        startFocusStream();
    }

    function scheduleFocusRetry(delay) {
        var f = S.focus;
        if (!f || document.visibilityState === 'hidden') return;
        if (f.retryTimer) clearTimeout(f.retryTimer);
        f.retryTimer = setTimeout(function () {
            if (!S.focus) return;
            S.focus.retryTimer = null;
            startFocusStream();
        }, delay);
    }

    function startFocusStream() {
        var f = S.focus;
        if (!f || f.live) return;
        if (document.visibilityState === 'hidden') return;
        if (f.retryTimer) { clearTimeout(f.retryTimer); f.retryTimer = null; }
        var inst = S.instances.get(f.instId);
        if (!inst) { showFocusOverlay('实例已不存在', f.hasFrame); return; }
        var token = getToken(f.instId);
        if (inst.authState !== 'paired' || !token) {
            showFocusOverlay('尚未授权该实例', f.hasFrame);
            return;
        }
        if (!inst.online) { showFocusOverlay('实例离线，等待恢复…', f.hasFrame); return; }
        if (!inst.reachable) { showFocusOverlay('实例暂不可达…', f.hasFrame); return; }
        var gen = ++f.gen;
        var ctrl = new AbortController();
        var live = {
            gen: gen, ctrl: ctrl, active: true, pending: null, drawing: false,
            lastFrameAt: 0, lastError: ''
        };
        f.live = live;
        if (!f.hasFrame) showFocusOverlay('正在连接实时预览…', false);
        var url = instBase(inst) + '/api/live?role=' + encodeURIComponent(f.roleId) +
            (f.hwnd ? '&hwnd=' + encodeURIComponent(f.hwnd) : '') +
            '&w=' + FOCUS_W + '&q=' + FOCUS_Q + '&fps=' + S.liveFps + '&_=' + Date.now();
        fetch(url, {
            headers: authHeaders(token), cache: 'no-store', signal: ctrl.signal
        }).then(function (resp) {
            if (!S.focus || S.focus !== f || f.gen !== gen) return null;
            if (resp.status === 401) { handleAuthLost(inst); throw new Error('授权已失效'); }
            var ctype = resp.headers.get('Content-Type') || '';
            if (!resp.ok || !resp.body || ctype.indexOf('application/x-zju-frames') !== 0) {
                return resp.json().then(function (data) {
                    throw new Error(frameErrorText(data));
                }, function () {
                    throw new Error('实时流失败（HTTP ' + resp.status + '）');
                });
            }
            var reader = resp.body.getReader();
            var acc = new Uint8Array(0);
            function pump() {
                return reader.read().then(function (res) {
                    if (!S.focus || S.focus !== f || f.gen !== gen) return null;
                    if (res.done) {
                        var endErr = new Error('实时流已结束');
                        endErr.streamEnded = true;
                        throw endErr;
                    }
                    acc = concatBytes(acc, res.value);
                    while (acc.length >= 5) {
                        var kind = acc[0];
                        var len = ((acc[1] << 24) | (acc[2] << 16) | (acc[3] << 8) | acc[4]) >>> 0;
                        if (len > 4 * 1024 * 1024) throw new Error('帧数据异常');
                        if (acc.length < 5 + len) break;
                        var payload = acc.subarray(5, 5 + len);
                        acc = acc.slice(5 + len);
                        handleFocusFrame(f, live, gen, kind, payload);
                        if (!S.focus || S.focus !== f || f.gen !== gen) return null;
                    }
                    return pump();
                });
            }
            return pump();
        }).catch(function (err) {
            if (!S.focus || S.focus !== f || f.gen !== gen) return;
            f.live = null;
            if (err && err.name === 'AbortError') return;
            if (err && err.streamEnded) {
                // 单流时长上限到达后静默重连
                scheduleFocusRetry(200);
                return;
            }
            showFocusOverlay('实时预览中断：' + ((err && err.message) || '连接断开'), f.hasFrame);
            scheduleFocusRetry(1200);
        });
    }

    function handleFocusFrame(f, live, gen, kind, payload) {
        if (!S.focus || S.focus !== f || f.gen !== gen) return;
        if (kind === 1) {
            // 只保留最新帧，解码/绘制落后时丢中间帧保持实时
            live.pending = payload;
            if (!live.drawing) drawFocusNext(f, live);
        } else if (kind === 2) {
            try {
                var data = JSON.parse(new TextDecoder('utf-8').decode(payload));
                live.lastError = frameErrorText(data);
                showFocusOverlay(live.lastError, f.hasFrame);
            } catch (e) {}
        }
    }

    function drawFocusNext(f, live) {
        if (!S.focus || S.focus !== f || f.gen !== live.gen || !live.pending) return;
        var payload = live.pending;
        live.pending = null;
        live.drawing = true;
        var finish = function () {
            live.drawing = false;
            if (S.focus === f && f.gen === live.gen && live.pending) drawFocusNext(f, live);
        };
        if (typeof createImageBitmap === 'function' && elFocusCanvas) {
            var blob = new Blob([payload], { type: 'image/jpeg' });
            createImageBitmap(blob).then(function (bitmap) {
                try {
                    if (!S.focus || S.focus !== f || f.gen !== live.gen) return;
                    var ctx = elFocusCanvas.getContext('2d');
                    if (!ctx) return;
                    ctx.drawImage(bitmap, 0, 0, elFocusCanvas.width, elFocusCanvas.height);
                    live.lastFrameAt = Date.now();
                    f.hasFrame = true;
                    f.error = '';
                    elFocusCanvas.classList.remove('hidden');
                    elFocusImg.classList.add('hidden');
                    showFocusOverlay('', false);
                } finally {
                    if (bitmap && bitmap.close) bitmap.close();
                }
            }).catch(function () {}).then(finish);
        } else {
            var url = URL.createObjectURL(new Blob([payload], { type: 'image/jpeg' }));
            if (!S.focus || S.focus !== f || f.gen !== live.gen) {
                try { URL.revokeObjectURL(url); } catch (e) {}
                finish();
                return;
            }
            var oldUrl = f.imgUrl;
            f.imgUrl = url;
            elFocusImg.src = url;
            elFocusImg.classList.remove('hidden', 'dim');
            live.lastFrameAt = Date.now();
            f.hasFrame = true;
            f.error = '';
            showFocusOverlay('', false);
            if (oldUrl) {
                setTimeout(function () { try { URL.revokeObjectURL(oldUrl); } catch (e) {} }, 1200);
            }
            finish();
        }
    }

    /* ================= 日志弹窗 ================= */

    function openLogs(instId, roleId, hwnd, label) {
        closeLogs();
        var inst = S.instances.get(instId);
        if (!inst) { showToast('实例不存在', true); return; }
        if (!getToken(instId)) { showToast('尚未授权该实例', true); return; }
        S.logs = {
            instId: instId, roleId: String(roleId || ''), hwnd: Number(hwnd || 0) || 0,
            label: label || roleId || '', tab: 'role', lines: [], since: 0,
            loading: false, timer: null, generation: 0, loadedOnce: false
        };
        var ltarget = findWindow(instId, roleId, hwnd);
        var lident = cardIdentity(ltarget && ltarget.row ? ltarget.row : null, roleId);
        var lname = lident.name || label || roleId;
        elLogsTitle.textContent = '日志 · ' + lname;
        elLogsSub.textContent = (lident.server ? lident.server + ' · ' : '') +
            (inst.display_name || '') + ' · ' + (inst.device || '') +
            ' · 角色ID ' + roleId + (inst.self ? ' · 本机入口' : ' · ' + (inst.host || '') + ':' + (inst.http_port || ''));
        document.querySelectorAll('#logs-tabs .tab').forEach(function (b) {
            b.classList.toggle('active', b.getAttribute('data-logtab') === 'role');
        });
        elLogsCount.textContent = '';
        elLogsBox.innerHTML = '<div class="log-empty">加载中…</div>';
        elLogsModal.classList.remove('hidden');
        logsCycle();
    }

    function closeLogs() {
        if (!S.logs) return;
        S.logs.generation++;
        clearTimeout(S.logs.timer);
        S.logs = null;
        elLogsModal.classList.add('hidden');
    }

    function scheduleLogs(delay) {
        if (!S.logs) return;
        if (S.logs.timer) clearTimeout(S.logs.timer);
        S.logs.timer = setTimeout(logsCycle, Math.max(50, delay));
    }

    function logsCycle() {
        if (!S.logs) return;
        var lv = S.logs;
        if (document.visibilityState === 'hidden') { scheduleLogs(800); return; }
        if (lv.loading) return;
        var inst = S.instances.get(lv.instId);
        if (!inst) { scheduleLogs(1000); return; }
        var token = getToken(lv.instId);
        if (!token) { closeLogs(); return; }
        var gen = lv.generation;
        var roleParam = lv.tab === 'role' ? ('&role=' + encodeURIComponent(lv.roleId)) : '';
        var url = instBase(inst) + '/api/logs?since=' + lv.since + roleParam;
        lv.loading = true;
        var start = Date.now();
        fetchJson(url, { headers: authHeaders(token) }, 3000).then(function (data) {
            lv.loading = false;
            if (!S.logs || S.logs.generation !== gen) return;
            var lines = data.lines || [];
            if (lines.length) {
                lv.lines = lv.lines.concat(lines);
                if (lv.lines.length > MAX_LOG_LINES) lv.lines = lv.lines.slice(-MAX_LOG_LINES);
            }
            lv.since = data.since != null ? data.since : lv.since;
            if (!lv.loadedOnce || lines.length) {
                lv.loadedOnce = true;
                renderLogs(false);
            }
            scheduleLogs(LOGS_POLL_MS - (Date.now() - start));
        }).catch(function (err) {
            lv.loading = false;
            if (!S.logs || S.logs.generation !== gen) return;
            if (err && err.status === 401) {
                handleAuthLost(inst);
                closeLogs();
                return;
            }
            scheduleLogs(LOGS_POLL_MS);
        });
    }

    function renderLogs(forceScroll) {
        if (!S.logs) return;
        var lv = S.logs;
        elLogsCount.textContent = lv.lines.length ? (lv.lines.length + ' 行') : '';
        if (!lv.lines.length) {
            elLogsBox.innerHTML = '<div class="log-empty">暂无日志（任务未运行或尚未产生输出）。</div>';
            return;
        }
        var atBottom = elLogsBox.scrollHeight - elLogsBox.scrollTop - elLogsBox.clientHeight < 40;
        var prevTop = elLogsBox.scrollTop;
        elLogsBox.innerHTML = lv.lines.map(function (it) {
            var text = String(it.text || '');
            var cls = 'log-line';
            if (text.indexOf('[ERROR]') >= 0) cls += ' err';
            else if (text.indexOf('[WARN]') >= 0) cls += ' warn';
            return '<div class="' + cls + '">' + esc(text) + '</div>';
        }).join('');
        if (forceScroll || atBottom) elLogsBox.scrollTop = elLogsBox.scrollHeight;
        else elLogsBox.scrollTop = prevTop;
    }

    function setLogsTab(tab) {
        if (!S.logs || S.logs.tab === tab) return;
        S.logs.tab = tab;
        S.logs.lines = [];
        S.logs.since = 0;
        S.logs.loadedOnce = false;
        document.querySelectorAll('#logs-tabs .tab').forEach(function (b) {
            b.classList.toggle('active', b.getAttribute('data-logtab') === tab);
        });
        elLogsBox.innerHTML = '<div class="log-empty">加载中…</div>';
        logsCycle();
    }

    /* ================= 事件绑定 ================= */

    elLayout.addEventListener('click', function (ev) {
        var el = ev.target.closest('[data-action]');
        if (!el) return;
        var action = el.dataset.action;
        var key = el.dataset.key || '';
        var instId = el.dataset.inst || '';
        if (action === 'toggle_device') { toggleDevice(el.dataset.device || ''); return; }
        if (action === 'pair') {
            var instPair = S.instances.get(instId);
            if (instPair) requestPair(instPair);
            return;
        }
        if (action === 'dismiss') {
            var instDismiss = S.instances.get(instId);
            if (instDismiss && !instDismiss.online) {
                S.hiddenOffline.add(instId);
                writeJson('lan_hidden_offline', Array.from(S.hiddenOffline));
                S.layoutSig = '';
                scheduleRender();
            }
            return;
        }
        if (action === 'logs') {
            var fr = S.frames.get(key);
            if (fr) openLogs(fr.instId, fr.roleId, fr.hwnd, fr.label);
            return;
        }
        if (action === 'focus') { openFocus(key); return; }
        if (action === 'start_window' || action === 'stop_window') {
            var card = S.cards.get(key);
            var fr2 = S.frames.get(key);
            var inst = fr2 ? S.instances.get(fr2.instId) : null;
            if (!inst || !fr2) return;
            var body = action === 'start_window'
                ? { action: 'start_window', role_id: fr2.roleId, hwnd: fr2.hwnd || null }
                : { action: 'stop_window', role_id: fr2.roleId };
            postAction(inst, body);
            return;
        }
        if (action === 'start_all' || action === 'stop_all') {
            var instAll = S.instances.get(instId);
            if (instAll) postAction(instAll, { action: action });
        }
    });

    elLayout.addEventListener('keydown', function (ev) {
        if (ev.key !== 'Enter' && ev.key !== ' ') return;
        var el = ev.target.closest('.thumb[data-action="focus"]');
        if (!el) return;
        ev.preventDefault();
        openFocus(el.dataset.key || '');
    });

    elFilterChips.addEventListener('click', function (ev) {
        var btn = ev.target.closest('[data-filter]');
        if (!btn) return;
        S.filter = btn.dataset.filter || 'all';
        elFilterChips.querySelectorAll('[data-filter]').forEach(function (b) {
            b.setAttribute('aria-pressed', b === btn ? 'true' : 'false');
        });
        applyFilters(true);
        abortFramesForHidden();
    });

    elSearch.addEventListener('input', function () {
        clearTimeout(S.searchDebounce);
        S.searchDebounce = setTimeout(function () {
            S.query = elSearch.value || '';
            applyFilters(true);
            abortFramesForHidden();
        }, 100);
    });
    elSearch.addEventListener('keydown', function (ev) {
        if (ev.key === 'Escape') {
            elSearch.value = '';
            S.query = '';
            applyFilters(true);
            elSearch.blur();
        }
    });

    elHoverLive.addEventListener('click', function () { setHoverLive(!S.hoverLive); });

    function cardKeyFromEvent(ev) {
        var target = ev.target;
        if (!target || !target.closest) return '';
        var card = target.closest('.win-card');
        return card ? (card.dataset.key || '') : '';
    }
    elLayout.addEventListener('pointerover', function (ev) {
        if (ev.pointerType && ev.pointerType !== 'mouse') return;
        var key = cardKeyFromEvent(ev);
        if (key) setHoverKey(key);
    });
    elLayout.addEventListener('pointerout', function (ev) {
        if (ev.pointerType && ev.pointerType !== 'mouse') return;
        var key = cardKeyFromEvent(ev);
        if (!key || S.hoverKey !== key) return;
        var to = ev.relatedTarget;
        var toCard = (to && to.closest) ? to.closest('.win-card') : null;
        if (toCard && toCard.dataset.key === key) return;
        setHoverKey('');
    });

    document.getElementById('btn-refresh').addEventListener('click', function () {
        var jobs = [];
        S.instances.forEach(function (inst) {
            if (inst.online && inst.authState === 'paired') jobs.push(refreshInstanceState(inst));
        });
        Promise.all([discoverTick()].concat(jobs)).then(function () {
            scheduleRender();
            refreshStaticFrames();
            showToast('已刷新');
        });
    });

    document.getElementById('btn-theme').addEventListener('click', function () {
        var light = !document.body.classList.contains('light');
        document.body.classList.toggle('light', light);
        try { localStorage.setItem('lan_theme', light ? 'light' : 'dark'); } catch (e) {}
    });

    // 详情弹窗事件
    elFocusModal.addEventListener('click', function (ev) {
        if (ev.target === elFocusModal) { closeFocus(); return; }
        var btn = ev.target.closest('[data-focus-act]');
        if (!btn || btn.disabled || !S.focus) return;
        var f = S.focus;
        var target = findWindow(f.instId, f.roleId, f.hwnd);
        if (!target) return;
        var inst = target.inst, row = target.row;
        var act = btn.dataset.focusAct;
        if (act === 'logs') {
            openLogs(f.instId, f.roleId, f.hwnd, f.label);
            return;
        }
        if (!row) return;
        var roleId = String(row.role_id || row.key || f.roleId);
        var hwnd = row.hwnd || f.hwnd || null;
        if (act === 'start_window') postAction(inst, { action: 'start_window', role_id: roleId, hwnd: hwnd });
        else if (act === 'stop_window') postAction(inst, { action: 'stop_window', role_id: roleId });
        else if (act === 'select_window') postAction(inst, { action: 'select_window', role_id: roleId, hwnd: hwnd });
    });
    elFocusModal.addEventListener('change', function (ev) {
        if (!S.focus) return;
        if (ev.target && ev.target.id === 'focus-scheme') {
            var target = findWindow(S.focus.instId, S.focus.roleId, S.focus.hwnd);
            if (!target || !target.inst) return;
            var f = S.focus;
            var name = ev.target.value;
            if (!name || f.schemePending) return;
            f.schemePending = name;
            f.schemeForceValue = false;
            updateFocusChrome();
            postAction(target.inst, { action: 'switch_scheme', name: name }).then(function () {
                if (S.focus !== f) return;
                f.schemePending = '';
                f.schemeForceValue = true;
                updateFocusChrome();
            });
        }
    });
    if (elFocusScheme) {
        elFocusScheme.addEventListener('focusout', function () {
            if (S.focus) updateFocusChrome();
        });
    }
    document.getElementById('focus-close').addEventListener('click', closeFocus);
    if (elLiveFps) {
        elLiveFps.addEventListener('change', function () { setLiveFps(elLiveFps.value); });
    }
    if (elFocusFps) {
        elFocusFps.addEventListener('change', function () { setLiveFps(elFocusFps.value); });
    }

    // 日志弹窗事件
    document.getElementById('logs-close').addEventListener('click', closeLogs);
    elLogsModal.addEventListener('click', function (ev) {
        if (ev.target === elLogsModal) closeLogs();
    });
    document.getElementById('logs-tabs').addEventListener('click', function (ev) {
        var btn = ev.target.closest('[data-logtab]');
        if (btn) setLogsTab(btn.getAttribute('data-logtab'));
    });

    document.addEventListener('keydown', function (ev) {
        if (ev.key !== 'Escape') return;
        if (S.logs) { closeLogs(); return; }
        if (S.focus) { closeFocus(); return; }
        if (document.activeElement === elSearch) { elSearch.value = ''; S.query = ''; applyFilters(true); }
    });

    document.addEventListener('visibilitychange', function () {
        if (document.visibilityState === 'hidden') {
            setHoverKey('');
            abortAllFrameFetches();
            if (S.focus) stopFocusStream();
        } else {
            if (S.focus) updateFocusChrome();
            if (S.logs && !S.logs.loading) logsCycle();
            discoverTick().then(scheduleRender);
        }
    });

    /* ================= 初始化 ================= */

    (function init() {
        var hidden = readJson('lan_hidden_offline', []);
        if (Array.isArray(hidden)) hidden.forEach(function (id) { S.hiddenOffline.add(String(id)); });
        var collapsed = readJson('lan_collapsed_devices', []);
        if (Array.isArray(collapsed)) collapsed.forEach(function (d) { S.collapsedDevices.add(String(d)); });
        try {
            if (localStorage.getItem('lan_theme') === 'light') document.body.classList.add('light');
        } catch (e) {}
        try {
            S.hoverLive = localStorage.getItem('lan_hover_live') !== '0';
        } catch (e) {}
        S.liveFps = loadLiveFps();
        applyLiveFpsToSelects();
        elHoverLive.setAttribute('aria-pressed', S.hoverLive ? 'true' : 'false');
        elHoverLive.classList.toggle('active', S.hoverLive);
        elHoverLiveText.textContent = S.hoverLive ? '悬停实时：开' : '悬停实时：关';
        if (typeof IntersectionObserver !== 'undefined') {
            S.observer = new IntersectionObserver(onCardIntersect, {
                root: null, rootMargin: '160px 60px', threshold: 0.01
            });
        }
        // 启动发现 + 实时推送 + 兜底轮询
        discoverTick().then(function () {
            render(false);
            scheduleDiscover();
        }, function () {
            render(false);
            scheduleDiscover();
        });
        setInterval(pollPendingPairs, PAIR_POLL_MS);
        setInterval(fallbackPollTick, FALLBACK_POLL_MS);
        setInterval(function () { if (S.focus) updateFocusChrome(); }, 1000);
    })();
})();
