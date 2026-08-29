// static/script.js - 完整版（含饼图等所有函数）
window.selectedGoldPrices = window.selectedGoldPrices || [];
window.selectedRedPrices = window.selectedRedPrices || [];
window.selectedGoldRegions = window.selectedGoldRegions || [];
window.selectedRedRegions = window.selectedRedRegions || [];
window.ocrKnownGoldCountFromScreen = window.ocrKnownGoldCountFromScreen || false;
window.lastAnalyzeResult = window.lastAnalyzeResult || null;
let lowestBidValue = null;
let selectedGoldPrices = window.selectedGoldPrices;
let selectedRedPrices = window.selectedRedPrices;
let selectedGoldRegions = window.selectedGoldRegions;
let selectedRedRegions = window.selectedRedRegions;
let warehouseLayoutState = {
    cellSize: 14,
    gap: 2,
    step: 16,
    shellPadding: 8
};
let warehouseLayoutObserver = null;
let warehouseLayoutResizeHandler = null;
let warehouseLayoutSyncQueued = false;
let goldPricePool = [];
let redPricePool = [];
let goldDimensionPool = [];
let goldNamePool = [];
let redDimensionPool = [];
let redNamePool = [];
let warehouseItemPools = {
    gold: [],
    red: []
};
let priceOptionsReady = Promise.resolve();
const COUNT_COMBO_CONFIG = {
    total_items: {
        max: 50,
        menuId: 'total_items_menu',
        suffix: '件'
    },
    purple_count: {
        max: 40,
        menuId: 'purple_count_menu',
        suffix: '件'
    }
};
const ESTIMATED_GOLD_CUTOFF = 6;
const THEME_STORAGE_KEY = 'auction-theme';
const draggableButtonStates = {};
let isPinned = true;
let currentTheme = 'light';
const WAREHOUSE_GRID_COLS = 10;
const WAREHOUSE_GRID_ROWS = 25;
const warehouseSelectionState = {
    dragging: false,
    start: null,
    current: null,
    preview: null,
    pending: null,
    bound: false
};
const warehousePopupState = {
    visible: false,
    mode: null,
    regionId: null,
    quality: null,
    anchorX: 0,
    anchorY: 0
};

function normalizePriceList(values) {
    const list = Array.isArray(values)
        ? values
        : typeof values === 'string'
            ? values.split(/[\s,，]+/).filter(Boolean)
            : values == null
                ? []
                : [values];
    return list
        .map(v => {
            if (v === 'unknown') return 'unknown';
            const n = Number(String(v).replace(/,/g, '').trim());
            return Number.isFinite(n) ? n : null;
        })
        .filter(v => v === 'unknown' || Number.isFinite(v));
}

function normalizeComboPrices(comboInfo) {
    if (!comboInfo) return [];

    let rawPrices = [];
    if (Array.isArray(comboInfo)) {
        rawPrices = comboInfo;
    } else if (Array.isArray(comboInfo.prices)) {
        rawPrices = comboInfo.prices;
    } else if (typeof comboInfo.prices === 'string') {
        rawPrices = comboInfo.prices.split(/[\s,，+]+/);
    } else if (typeof comboInfo.price_str === 'string') {
        rawPrices = comboInfo.price_str.match(/\d[\d,]*/g) || [];
    } else if (typeof comboInfo.combo === 'string') {
        rawPrices = comboInfo.combo.split(/[\s,，+]+/);
    }

    return rawPrices
        .map(v => Number(String(v).replace(/,/g, '').trim()))
        .filter(v => Number.isFinite(v));
}

function getCountComboConfig(inputId) {
    return COUNT_COMBO_CONFIG[inputId] || null;
}

function getCountComboElements(inputId) {
    const config = getCountComboConfig(inputId);
    if (!config) return {};
    return {
        input: document.getElementById(inputId),
        menu: document.getElementById(config.menuId),
        toggle: document.querySelector(`[data-count-combo-toggle="${inputId}"]`)
    };
}

function renderCountComboMenu(inputId) {
    const config = getCountComboConfig(inputId);
    const elements = getCountComboElements(inputId);
    if (!config || !elements.menu) {
        return;
    }

    if (elements.menu.dataset.rendered === '1') {
        return;
    }

    const fragment = document.createDocumentFragment();
    for (let i = 1; i <= config.max; i++) {
        const item = document.createElement('button');
        item.type = 'button';
        item.className = 'count-combo-menu-item';
        item.textContent = `${i}${config.suffix ? ` ${config.suffix}` : ''}`;
        item.addEventListener('click', () => {
            setCountComboValue(inputId, i);
            closeCountCombos();
        });
        fragment.appendChild(item);
    }

    elements.menu.innerHTML = '';
    elements.menu.appendChild(fragment);
    elements.menu.dataset.rendered = '1';
}

function setCountComboValue(inputId, value) {
    const elements = getCountComboElements(inputId);
    if (!elements.input) {
        return;
    }

    elements.input.value = String(Math.max(0, parseInt(value, 10) || 0));
    elements.input.dispatchEvent(new Event('input', { bubbles: true }));
    elements.input.dispatchEvent(new Event('change', { bubbles: true }));
}

function openCountCombo(inputId) {
    const config = getCountComboConfig(inputId);
    const elements = getCountComboElements(inputId);
    if (!config || !elements.menu || !elements.toggle) {
        return;
    }

    closeCountCombos(inputId);
    elements.menu.hidden = false;
    elements.toggle.setAttribute('aria-expanded', 'true');
}

function closeCountCombos(exceptInputId = null) {
    Object.keys(COUNT_COMBO_CONFIG).forEach((inputId) => {
        if (exceptInputId && inputId === exceptInputId) {
            return;
        }
        const config = getCountComboConfig(inputId);
        const elements = getCountComboElements(inputId);
        if (!config) {
            return;
        }
        if (elements.menu) {
            elements.menu.hidden = true;
        }
        if (elements.toggle) {
            elements.toggle.setAttribute('aria-expanded', 'false');
        }
    });
}

function toggleCountCombo(inputId) {
    const config = getCountComboConfig(inputId);
    const elements = getCountComboElements(inputId);
    if (!config || !elements.menu) {
        return;
    }

    const shouldOpen = elements.menu.hidden;
    closeCountCombos();
    if (shouldOpen) {
        elements.menu.hidden = false;
        if (elements.toggle) {
            elements.toggle.setAttribute('aria-expanded', 'true');
        }
    }
}

function initCountCombos() {
    Object.keys(COUNT_COMBO_CONFIG).forEach((inputId) => {
        const config = getCountComboConfig(inputId);
        const elements = getCountComboElements(inputId);
        if (!config || !elements.input || !elements.menu || !elements.toggle) {
            return;
        }

        renderCountComboMenu(inputId);

        if (!elements.input.dataset.comboBound) {
            elements.input.addEventListener('keydown', (event) => {
                if (event.key === 'ArrowDown') {
                    event.preventDefault();
                    openCountCombo(inputId);
                } else if (event.key === 'Escape') {
                    closeCountCombos();
                }
            });
            elements.input.addEventListener('blur', () => {
                window.setTimeout(() => {
                    const activeElement = document.activeElement;
                    if (!activeElement || !activeElement.closest || !activeElement.closest('.count-combo')) {
                        closeCountCombos();
                    }
                }, 120);
            });
            elements.input.dataset.comboBound = '1';
        }

        if (!elements.toggle.dataset.comboBound) {
            elements.toggle.addEventListener('click', (event) => {
                event.preventDefault();
                event.stopPropagation();
                toggleCountCombo(inputId);
            });
            elements.toggle.dataset.comboBound = '1';
        }
    });

    if (!document.body.dataset.countComboDocBound) {
        document.addEventListener('click', (event) => {
            if (!event.target.closest || !event.target.closest('.count-combo')) {
                closeCountCombos();
            }
        });
        document.body.dataset.countComboDocBound = '1';
    }
}

function escapeHtml(value) {
    return String(value ?? '').replace(/[&<>"']/g, (ch) => ({
        '&': '&amp;',
        '<': '&lt;',
        '>': '&gt;',
        '"': '&quot;',
        '\'': '&#39;'
    }[ch]));
}

function getWarehouseMeta(type) {
    if (type === 'gold') {
        return { label: '金色', prices: goldPricePool, dimensions: goldDimensionPool, names: goldNamePool, listId: 'warehouse-gold-candidates' };
    }
    return { label: '红色', prices: redPricePool, dimensions: redDimensionPool, names: redNamePool, listId: 'warehouse-red-candidates' };
}

function getWarehouseItems(type) {
    return Array.isArray(warehouseItemPools[type]) ? warehouseItemPools[type] : [];
}

function normalizeWarehouseRegion(region, kind) {
    const normalized = region || {};
    const nextKind = normalized.kind === 'gold' || normalized.kind === 'red' ? normalized.kind : kind;
    const nextWidth = Math.max(1, Number(normalized.width) || 1);
    const nextHeight = Math.max(1, Number(normalized.height) || 1);
    const nextCol = Math.max(1, Number(normalized.col) || 1);
    const nextRow = Math.max(1, Number(normalized.row) || 1);
    if (!normalized.id) {
        normalized.id = `warehouse-${nextKind}-${nextCol}-${nextRow}-${nextWidth}x${nextHeight}-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
    }
    normalized.kind = nextKind;
    normalized.col = nextCol;
    normalized.row = nextRow;
    normalized.width = nextWidth;
    normalized.height = nextHeight;
    normalized.quality = normalized.quality === 'gold' || normalized.quality === 'red' ? normalized.quality : nextKind;
    const confirmedPrice = Number(normalized.confirmedPrice);
    normalized.confirmedPrice = Number.isFinite(confirmedPrice) && confirmedPrice > 0 ? confirmedPrice : null;
    normalized.name = normalized.name || null;
    return normalized;
}

function getWarehouseConfirmedPrice(region) {
    const value = Number(region && region.confirmedPrice);
    return Number.isFinite(value) && value > 0 ? value : null;
}

function getWarehouseRegionQuality(region) {
    return region && region.kind === 'red' ? 'red' : 'gold';
}

function getWarehouseRegionById(id) {
    if (!id) return null;
    const allRegions = [...selectedGoldRegions, ...selectedRedRegions];
    return allRegions.find(region => region && region.id === id) || null;
}

function addSelectedPriceOccurrence(type, price) {
    const value = Number(price);
    if (!Number.isFinite(value)) return;
    if (type === 'gold') {
        selectedGoldPrices = selectedGoldPrices.concat(value);
        window.selectedGoldPrices = selectedGoldPrices;
        renderSelectedPrices('gold');
    } else {
        selectedRedPrices = selectedRedPrices.concat(value);
        window.selectedRedPrices = selectedRedPrices;
        renderSelectedPrices('red');
    }
}

function removeSelectedPriceOccurrence(type, price) {
    const value = Number(price);
    if (!Number.isFinite(value)) return;
    if (type === 'gold') {
        const idx = selectedGoldPrices.findIndex(item => Number(item) === value);
        if (idx >= 0) {
            selectedGoldPrices.splice(idx, 1);
            window.selectedGoldPrices = selectedGoldPrices;
            renderSelectedPrices('gold');
        }
    } else {
        const idx = selectedRedPrices.findIndex(item => Number(item) === value);
        if (idx >= 0) {
            selectedRedPrices.splice(idx, 1);
            window.selectedRedPrices = selectedRedPrices;
            renderSelectedPrices('red');
        }
    }
}

function getWarehouseCellFromPoint(clientX, clientY) {
    const grid = document.getElementById('warehouse-grid');
    if (!grid) return null;

    const hitTarget = document.elementFromPoint(clientX, clientY);
    const hitCell = hitTarget && hitTarget.closest ? hitTarget.closest('.warehouse-cell') : null;
    if (hitCell && grid.contains(hitCell)) {
        const row = Number(hitCell.dataset.row);
        const col = Number(hitCell.dataset.col);
        if (Number.isFinite(row) && Number.isFinite(col)) {
            return { col, row };
        }
    }

    const metrics = getWarehouseLayoutMetrics();
    if (!metrics || !Number.isFinite(metrics.cellWidth) || !Number.isFinite(metrics.cellHeight)) {
        return null;
    }
    const x = clientX - metrics.absoluteLeft;
    const y = clientY - metrics.absoluteTop;
    if (x < 0 || y < 0) return null;
    const col = Math.floor(x / metrics.stepX) + 1;
    const row = Math.floor(y / metrics.stepY) + 1;
    if (col < 1 || col > WAREHOUSE_GRID_COLS || row < 1 || row > WAREHOUSE_GRID_ROWS) return null;
    const withinX = x - (col - 1) * metrics.stepX;
    const withinY = y - (row - 1) * metrics.stepY;
    if (withinX < 0 || withinY < 0 || withinX > metrics.cellWidth || withinY > metrics.cellHeight) return null;
    return { col, row };
}

function getWarehouseRegionBounds(startCell, endCell) {
    if (!startCell || !endCell) return null;
    const col1 = Math.min(startCell.col, endCell.col);
    const row1 = Math.min(startCell.row, endCell.row);
    const col2 = Math.max(startCell.col, endCell.col);
    const row2 = Math.max(startCell.row, endCell.row);
    return { col: col1, row: row1, width: col2 - col1 + 1, height: row2 - row1 + 1 };
}

function getWarehouseCellRect(row, col) {
    const grid = document.getElementById('warehouse-grid');
    const overlay = document.getElementById('warehouse-overlay-layer');
    if (!grid) return null;
    const cell = grid.querySelector(`.warehouse-cell[data-row="${row}"][data-col="${col}"]`);
    if (!cell) return null;
    const cellRect = cell.getBoundingClientRect();
    const baseRect = (overlay || grid).getBoundingClientRect();
    return {
        left: cellRect.left - baseRect.left,
        top: cellRect.top - baseRect.top,
        width: cellRect.width,
        height: cellRect.height
    };
}

function syncWarehouseGridLayout() {
    const grid = document.getElementById('warehouse-grid');
    const shell = document.getElementById('warehouse-grid-shell');
    if (!shell || !grid) {
        return warehouseLayoutState;
    }

    const firstCell = grid.querySelector('.warehouse-cell[data-row="1"][data-col="1"]');
    const secondCell = grid.querySelector('.warehouse-cell[data-row="1"][data-col="2"]');
    const belowCell = grid.querySelector('.warehouse-cell[data-row="2"][data-col="1"]');
    if (!firstCell) {
        return warehouseLayoutState;
    }

    const firstRect = firstCell.getBoundingClientRect();
    const secondRect = secondCell ? secondCell.getBoundingClientRect() : null;
    const belowRect = belowCell ? belowCell.getBoundingClientRect() : null;
    const computed = window.getComputedStyle(grid);
    const fallbackGap = Number.parseFloat(computed.columnGap || computed.gap) || 2;
    const gapX = secondRect ? Math.max(0, secondRect.left - firstRect.right) : fallbackGap;
    const gapY = belowRect ? Math.max(0, belowRect.top - firstRect.bottom) : gapX;
    const cellWidth = Math.max(1, firstRect.width);
    const cellHeight = Math.max(1, firstRect.height);

    warehouseLayoutState = {
        cellWidth,
        cellHeight,
        gapX,
        gapY,
        stepX: cellWidth + gapX,
        stepY: cellHeight + gapY,
        absoluteLeft: firstRect.left,
        absoluteTop: firstRect.top,
    };
    return warehouseLayoutState;
}

function getWarehouseLayoutMetrics() {
    return syncWarehouseGridLayout();
}

function getWarehouseRegionRect(region) {
    const first = getWarehouseCellRect(region.row, region.col);
    const last = getWarehouseCellRect(region.row + region.height - 1, region.col + region.width - 1);
    if (first && last) {
        return {
            left: first.left,
            top: first.top,
            width: (last.left + last.width) - first.left,
            height: (last.top + last.height) - first.top
        };
    }
    const metrics = getWarehouseLayoutMetrics();
    return {
        left: (region.col - 1) * metrics.stepX,
        top: (region.row - 1) * metrics.stepY,
        width: region.width * metrics.cellWidth + (region.width - 1) * metrics.gapX,
        height: region.height * metrics.cellHeight + (region.height - 1) * metrics.gapY
    };
}

function getWarehouseRegionLabelStyle(region) {
    const width = Math.max(1, Number(region && region.width) || 1);
    const height = Math.max(1, Number(region && region.height) || 1);
    const vertical = height > width;
    const fontSize = Math.max(8, Math.min(14, Math.round(Math.min(width, height) * 4)));
    const styles = [
        `font-size:${fontSize}px`,
        'line-height:1',
        'pointer-events:none'
    ];
    if (vertical) {
        styles.push('writing-mode:vertical-rl');
        styles.push('text-orientation:mixed');
        styles.push('white-space:normal');
        styles.push('letter-spacing:0.06em');
    } else {
        styles.push('writing-mode:horizontal-tb');
        styles.push('white-space:nowrap');
    }
    return {
        style: styles.join(';'),
        className: vertical ? ' is-vertical' : ' is-horizontal'
    };
}

function matchWarehouseCandidates(type, width, height) {
    const items = getWarehouseItems(type);
    const matches = [];
    for (const item of items) {
        const dim = Array.isArray(item.dimension) ? item.dimension : [];
        const price = Number(item.price);
        const dimW = Number(dim[0]);
        const dimH = Number(dim[1]);
        if (!Number.isFinite(price) || !Number.isFinite(dimW) || !Number.isFinite(dimH)) continue;
        if (dimW === width && dimH === height) {
            matches.push({
                price,
                name: item.name || '',
                width: dimW,
                height: dimH,
                has_image: item.has_image !== false
            });
        }
    }
    return matches;
}

function updateWarehouseToggleState() {
    const panel = document.getElementById('warehouse-panel');
    const label = document.getElementById('warehouse-toggle-state');
    const btn = document.getElementById('warehouse-toggle-btn');
    const collapsed = !panel || panel.classList.contains('is-collapsed');
    if (label) label.textContent = collapsed ? '展开' : '收起';
    if (btn) btn.setAttribute('aria-expanded', collapsed ? 'false' : 'true');
}

function ensureWarehousePopupRoot() {
    let root = document.getElementById('warehouse-popup-root');
    if (root) return root;
    root = document.createElement('div');
    root.id = 'warehouse-popup-root';
    root.className = 'warehouse-popup-root is-hidden';
    root.innerHTML = `
        <div id="warehouse-popup-backdrop" class="warehouse-popup-backdrop"></div>
        <div id="warehouse-popup-panel" class="warehouse-popup-panel" role="dialog" aria-modal="false"></div>
    `;
    document.body.appendChild(root);
    const backdrop = root.querySelector('#warehouse-popup-backdrop');
    if (backdrop) backdrop.addEventListener('click', hideWarehousePopup);
    return root;
}

function clampWarehousePopupPosition(panel, x, y) {
    const margin = 12;
    const rect = panel.getBoundingClientRect();
    const maxX = Math.max(margin, window.innerWidth - rect.width - margin);
    const maxY = Math.max(margin, window.innerHeight - rect.height - margin);
    return {
        left: Math.max(margin, Math.min(x, maxX)),
        top: Math.max(margin, Math.min(y, maxY))
    };
}

function hideWarehousePopup() {
    const root = document.getElementById('warehouse-popup-root');
    if (!root) return;
    root.classList.add('is-hidden');
    warehousePopupState.visible = false;
    warehousePopupState.mode = null;
    warehousePopupState.regionId = null;
    warehousePopupState.quality = null;
    warehouseSelectionState.pending = null;
}

function renderWarehousePopupShell(contentHtml, title, subtitle, x, y) {
    const root = ensureWarehousePopupRoot();
    const panel = root.querySelector('#warehouse-popup-panel');
    if (!panel) return;
    panel.innerHTML = `
        <div class="warehouse-popup-head">
            <div class="warehouse-popup-title">${escapeHtml(title || '')}</div>
            <button type="button" class="warehouse-popup-close" onclick="hideWarehousePopup()">×</button>
        </div>
        ${subtitle ? `<div class="warehouse-popup-subtitle">${escapeHtml(subtitle)}</div>` : ''}
        <div class="warehouse-popup-body">${contentHtml}</div>
    `;
    root.classList.remove('is-hidden');
    warehousePopupState.visible = true;
    requestAnimationFrame(() => {
        const pos = clampWarehousePopupPosition(panel, x, y);
        panel.style.left = `${pos.left}px`;
        panel.style.top = `${pos.top}px`;
    });
    panel.querySelectorAll('img.warehouse-candidate-image').forEach((img) => {
        if (img.dataset.bound === '1') return;
        img.dataset.bound = '1';
        img.addEventListener('error', () => {
            const wrap = img.closest('.warehouse-candidate-image-wrap');
            if (wrap) {
                wrap.classList.add('is-fallback');
            }
        });
    });
}

function renderWarehouseItemImage(item, quality) {
    const imageUrl = `/api/item-image/${quality}/${encodeURIComponent(item.price)}`;
    return `
        <div class="warehouse-candidate-image-wrap">
            <img class="warehouse-candidate-image" src="${imageUrl}" alt="${escapeHtml(item.name || String(item.price))}">
            <div class="warehouse-candidate-image-fallback">暂无截图</div>
        </div>
    `;
}

function renderWarehouseQualityPicker(region, x, y) {
    const goldMatches = matchWarehouseCandidates('gold', region.width, region.height);
    const redMatches = matchWarehouseCandidates('red', region.width, region.height);
    const choices = [];
    if (goldMatches.length > 0) {
        choices.push(`<button type="button" class="warehouse-choice-btn gold" onclick="confirmWarehouseSelectionQuality('gold')">🟡 金色</button>`);
    }
    if (redMatches.length > 0) {
        choices.push(`<button type="button" class="warehouse-choice-btn red" onclick="confirmWarehouseSelectionQuality('red')">🔴 红色</button>`);
    }
    if (choices.length === 0) {
        choices.push('<div class="warehouse-no-match">无匹配藏品</div>');
    }
    choices.push('<button type="button" class="warehouse-choice-btn neutral" onclick="hideWarehousePopup()">❌ 取消</button>');
    renderWarehousePopupShell(
        `<div class="warehouse-choice-list">${choices.join('')}</div>`,
        '选择品质',
        `${region.width}×${region.height}`,
        x,
        y
    );
    warehousePopupState.mode = 'quality';
    warehousePopupState.regionId = region.id;
    warehousePopupState.quality = null;
}

function confirmWarehouseSelectionQuality(quality) {
    const pending = warehouseSelectionState.pending;
    if (!pending || !pending.bounds) return;
    const bounds = pending.bounds;
    const x = pending.anchorX;
    const y = pending.anchorY;
    const region = addWarehouseRegion(quality, bounds);
    warehouseSelectionState.pending = null;
    if (!region) {
        hideWarehousePopup();
        return;
    }
    renderWarehouseRegions();
    openWarehouseCandidatePopup(region.id, quality, x, y);
}

function openWarehouseCandidatePopup(regionId, quality, x, y) {
    const region = getWarehouseRegionById(regionId);
    if (!region) return;
    const matches = matchWarehouseCandidates(quality, region.width, region.height);
    const currentPrice = getWarehouseConfirmedPrice(region);
    const currentName = region.name || '';
    const cards = matches.length > 0
        ? matches.map((item) => {
            const selected = currentPrice === item.price;
            return `
                <button type="button" class="warehouse-candidate-card ${selected ? 'is-selected' : ''}" onclick="confirmWarehouseCandidate('${region.id}', '${quality}', ${item.price})">
                    ${renderWarehouseItemImage(item, quality)}
                    <div class="warehouse-candidate-text">
                        <div class="warehouse-candidate-name">${escapeHtml(item.name)}</div>
                        <div class="warehouse-candidate-meta">${item.price.toLocaleString()} | ${item.width}×${item.height}</div>
                        ${selected ? '<div class="warehouse-candidate-current">当前已确认</div>' : ''}
                    </div>
                </button>
            `;
        }).join('')
        : '<div class="warehouse-no-match">无匹配藏品</div>';
    const topAction = currentPrice != null
        ? `<button type="button" class="warehouse-choice-btn neutral" onclick="clearWarehouseRegionConfirmation('${region.id}')">取消确认</button>`
        : `<button type="button" class="warehouse-choice-btn ${quality === 'red' ? 'red' : 'gold'}" onclick="keepWarehouseRegionUnconfirmed('${region.id}')">❓未知</button>`;
    const popupNote = currentPrice != null
        ? `当前确认：${currentName || '未知'} ${currentPrice.toLocaleString()}`
        : '点击具体藏品可精确确认，或点“❓未知”';
    renderWarehousePopupShell(
        `
            <div class="warehouse-popup-note">${escapeHtml(popupNote)}</div>
            <div class="warehouse-popup-actions">
                ${topAction}
                <button type="button" class="warehouse-choice-btn neutral" onclick="hideWarehousePopup()">关闭</button>
            </div>
            <div class="warehouse-candidate-grid">${cards}</div>
        `,
        `${quality === 'gold' ? '金色' : '红色'}候选藏品`,
        `${region.width}×${region.height}`,
        x,
        y
    );
    warehousePopupState.mode = 'candidates';
    warehousePopupState.regionId = region.id;
    warehousePopupState.quality = quality;
}

function keepWarehouseRegionUnconfirmed(regionId) {
    const region = getWarehouseRegionById(regionId);
    if (!region) return;
    hideWarehousePopup();
    renderWarehouseRegions();
}

function openWarehouseRegionPopup(region, x, y) {
    if (!region) return;
    if (warehousePopupState.visible && warehousePopupState.mode === 'candidates' && warehousePopupState.regionId === region.id && getWarehouseConfirmedPrice(region) != null) {
        clearWarehouseRegionConfirmation(region.id);
        hideWarehousePopup();
        renderWarehouseRegions();
        return;
    }
    const quality = getWarehouseRegionQuality(region);
    openWarehouseCandidatePopup(region.id, quality, x, y);
}

function confirmWarehouseCandidate(regionId, quality, price) {
    const region = getWarehouseRegionById(regionId);
    if (!region) return;
    const matches = matchWarehouseCandidates(quality, region.width, region.height);
    const item = matches.find(candidate => Number(candidate.price) === Number(price));
    if (!item) return;
    const nextPrice = Number(price);
    const currentPrice = getWarehouseConfirmedPrice(region);
    if (currentPrice === nextPrice) {
        clearWarehouseRegionConfirmation(regionId);
        return;
    }
    if (currentPrice != null) {
        removeSelectedPriceOccurrence(quality, currentPrice);
    }
    region.confirmedPrice = nextPrice;
    region.name = item.name || null;
    addSelectedPriceOccurrence(quality, nextPrice);
    hideWarehousePopup();
    renderWarehouseRegions();
}

function clearWarehouseRegionConfirmation(regionId) {
    const region = getWarehouseRegionById(regionId);
    const currentPrice = getWarehouseConfirmedPrice(region);
    if (!region || currentPrice == null) return;
    const quality = getWarehouseRegionQuality(region);
    removeSelectedPriceOccurrence(quality, currentPrice);
    region.confirmedPrice = null;
    region.name = null;
    hideWarehousePopup();
    renderWarehouseRegions();
}

function toggleWarehousePanel(forceOpen) {
    const panel = document.getElementById('warehouse-panel');
    if (!panel) return;
    const shouldOpen = typeof forceOpen === 'boolean' ? forceOpen : panel.classList.contains('is-collapsed');
    panel.classList.toggle('is-collapsed', !shouldOpen);
    panel.hidden = !shouldOpen;
    updateWarehouseToggleState();
    if (shouldOpen) {
        syncWarehouseGridLayout();
        renderWarehouseRegions();
    }
}

function addWarehouseRegion(kind, bounds) {
    if (!bounds) return;
    const region = normalizeWarehouseRegion({
        col: bounds.col,
        row: bounds.row,
        width: bounds.width,
        height: bounds.height,
        confirmedPrice: null,
        name: null
    }, kind);
    if (kind === 'gold') {
        selectedGoldRegions = selectedGoldRegions.concat(region);
        window.selectedGoldRegions = selectedGoldRegions;
    } else {
        selectedRedRegions = selectedRedRegions.concat(region);
        window.selectedRedRegions = selectedRedRegions;
    }
    renderWarehouseRegions();
    return region;
}

function removeWarehouseRegion(kind, id) {
    if (!id) return;
    const region = getWarehouseRegionById(id);
    const confirmedPrice = getWarehouseConfirmedPrice(region);
    if (region && confirmedPrice != null) {
        removeSelectedPriceOccurrence(getWarehouseRegionQuality(region), confirmedPrice);
    }
    if (kind === 'gold') {
        selectedGoldRegions = selectedGoldRegions.filter(region => region.id !== id);
        window.selectedGoldRegions = selectedGoldRegions;
    } else {
        selectedRedRegions = selectedRedRegions.filter(region => region.id !== id);
        window.selectedRedRegions = selectedRedRegions;
    }
    renderWarehouseRegions();
}

function clearWarehouseRegions() {
    selectedGoldRegions = [];
    selectedRedRegions = [];
    window.selectedGoldRegions = [];
    window.selectedRedRegions = [];
    warehouseSelectionState.dragging = false;
    warehouseSelectionState.start = null;
    warehouseSelectionState.current = null;
    warehouseSelectionState.preview = null;
    hideWarehousePopup();
    renderWarehouseRegions();
}

function renderWarehouseCandidateColumn(type, regions) {
    const meta = getWarehouseMeta(type);
    const container = document.getElementById(meta.listId);
    if (!container) return;
    if (!regions || regions.length === 0) {
        container.innerHTML = `<div class="warehouse-empty">暂无${meta.label}区域</div>`;
        return;
    }
    const analysisResult = window.lastAnalyzeResult || {};
    const regionEstimates = Array.isArray(analysisResult.unconfirmed_red_region_estimates)
        ? analysisResult.unconfirmed_red_region_estimates
        : [];
    const combined = new Set();
    let unconfirmedEstimateIndex = 0;
    const blocks = regions.map((region, index) => {
        const candidates = matchWarehouseCandidates(type, region.width, region.height);
        candidates.forEach(item => combined.add(item.price));
        const confirmedPrice = getWarehouseConfirmedPrice(region);
        const estimateData = type === 'red' && confirmedPrice == null
            ? regionEstimates[unconfirmedEstimateIndex++] || null
            : null;
        const estimateText = estimateData && Number.isFinite(Number(estimateData.estimate))
            ? ` | 期望 ${Number(estimateData.estimate).toLocaleString()}`
            : '';
        const confirmedLabel = confirmedPrice != null
            ? `${region.name || '已确认'} ${confirmedPrice.toLocaleString()}`
            : `未确认${estimateText}`;
        return `
            <div class="warehouse-candidate-card warehouse-region-summary" data-region-id="${escapeHtml(region.id)}">
                <div class="warehouse-candidate-header">${index + 1}. ${region.width}×${region.height}</div>
                <div class="warehouse-candidate-meta">${confirmedLabel}</div>
                <div class="warehouse-candidate-meta">候选 ${candidates.length} 个</div>
            </div>
        `;
    }).join('');
    container.innerHTML = `
        <div class="warehouse-candidate-summary">${meta.label}候选价格池：${combined.size} 个</div>
        ${blocks}
    `;
}

function renderWarehouseRegions(previewRegion = null) {
    syncWarehouseGridLayout();
    const overlay = document.getElementById('warehouse-overlay-layer');
    if (overlay) {
        const regions = [
            ...selectedGoldRegions.map(region => normalizeWarehouseRegion(region, 'gold')),
            ...selectedRedRegions.map(region => normalizeWarehouseRegion(region, 'red'))
        ];
        if (previewRegion) {
            regions.push(previewRegion);
        }
        overlay.innerHTML = regions.map(region => {
            const rect = getWarehouseRegionRect(region);
            const previewClass = region.isPreview ? ' preview' : '';
            const kindClass = region.kind === 'red' ? 'red' : 'gold';
            const confirmedPrice = getWarehouseConfirmedPrice(region);
            const confirmedClass = confirmedPrice != null ? ' confirmed' : '';
            const labelStyle = getWarehouseRegionLabelStyle(region);
            const labelText = confirmedPrice != null
                ? `${region.name || '已确认'} ${confirmedPrice.toLocaleString()}`
                : `${region.width}×${region.height}`;
            return `
                <div class="warehouse-region ${kindClass}${confirmedClass}${previewClass}" data-region-id="${escapeHtml(region.id || '')}" data-region-kind="${kindClass}" data-preview="${region.isPreview ? '1' : '0'}" style="left:${rect.left}px;top:${rect.top}px;width:${rect.width}px;height:${rect.height}px;">
                    <span class="warehouse-region-label${labelStyle.className}" style="${escapeHtml(labelStyle.style)}">${escapeHtml(labelText)}</span>
                    ${region.isPreview ? '' : '<span class="warehouse-region-remove" title="删除区域">×</span>'}
                </div>
            `;
        }).join('');
        overlay.querySelectorAll('.warehouse-region').forEach((node) => {
            node.addEventListener('click', (event) => {
                event.stopPropagation();
                const removeTarget = event.target && event.target.closest ? event.target.closest('.warehouse-region-remove') : null;
                if (removeTarget) {
                    const region = getWarehouseRegionById(node.dataset.regionId);
                    if (!region) return;
                    removeWarehouseRegion(region.kind, region.id);
                    hideWarehousePopup();
                    return;
                }
                if (node.dataset.preview === '1') return;
                const region = getWarehouseRegionById(node.dataset.regionId);
                if (!region) return;
                openWarehouseRegionPopup(region, event.clientX, event.clientY);
            });
        });
    }
    renderWarehouseCandidateColumn('gold', selectedGoldRegions);
    renderWarehouseCandidateColumn('red', selectedRedRegions);
}

function initWarehouseGrid() {
    const grid = document.getElementById('warehouse-grid');
    if (!grid) return;
    const panel = document.getElementById('warehouse-panel');
    if (panel) {
        panel.hidden = panel.classList.contains('is-collapsed');
    }
    if (grid.dataset.initialized !== '1') {
        grid.dataset.initialized = '1';
        grid.innerHTML = '';
        for (let row = 1; row <= WAREHOUSE_GRID_ROWS; row++) {
            for (let col = 1; col <= WAREHOUSE_GRID_COLS; col++) {
                const cell = document.createElement('div');
                cell.className = 'warehouse-cell';
                cell.dataset.row = String(row);
                cell.dataset.col = String(col);
                grid.appendChild(cell);
            }
        }

        grid.addEventListener('mousedown', (event) => {
            if (event.button !== 0) return;
            const cell = getWarehouseCellFromPoint(event.clientX, event.clientY);
            if (!cell) return;
            warehouseSelectionState.dragging = true;
            warehouseSelectionState.start = cell;
            warehouseSelectionState.current = cell;
            warehouseSelectionState.preview = getWarehouseRegionBounds(cell, cell);
            renderWarehouseRegions({
                id: 'preview',
                kind: 'gold',
                isPreview: true,
                ...warehouseSelectionState.preview
            });
            event.preventDefault();
        });

        document.addEventListener('mousemove', (event) => {
            if (!warehouseSelectionState.dragging || !warehouseSelectionState.start) return;
            const cell = getWarehouseCellFromPoint(event.clientX, event.clientY);
            if (!cell) return;
            if (warehouseSelectionState.current && warehouseSelectionState.current.col === cell.col && warehouseSelectionState.current.row === cell.row) return;
            warehouseSelectionState.current = cell;
            warehouseSelectionState.preview = getWarehouseRegionBounds(warehouseSelectionState.start, cell);
            renderWarehouseRegions({
                id: 'preview',
                kind: 'gold',
                isPreview: true,
                ...warehouseSelectionState.preview
            });
        });

        document.addEventListener('mouseup', (event) => {
            if (!warehouseSelectionState.dragging) return;
            const startCell = warehouseSelectionState.start;
            const endCell = warehouseSelectionState.current || warehouseSelectionState.start;
            const bounds = getWarehouseRegionBounds(startCell, endCell);
            const anchorX = event && Number.isFinite(event.clientX) ? event.clientX : window.innerWidth / 2;
            const anchorY = event && Number.isFinite(event.clientY) ? event.clientY : window.innerHeight / 2;
            warehouseSelectionState.dragging = false;
            warehouseSelectionState.start = null;
            warehouseSelectionState.current = null;
            warehouseSelectionState.preview = null;
            if (!bounds) {
                renderWarehouseRegions();
                return;
            }
            const pendingRegion = normalizeWarehouseRegion({
                col: bounds.col,
                row: bounds.row,
                width: bounds.width,
                height: bounds.height,
                confirmedPrice: null,
                name: null
            }, 'gold');
            warehouseSelectionState.pending = {
                bounds,
                anchorX,
                anchorY,
                region: pendingRegion
            };
            renderWarehouseQualityPicker(pendingRegion, anchorX, anchorY);
        });
    }
    updateWarehouseToggleState();
    renderWarehouseRegions();
}

async function loadPriceOptions() {
    try {
        const [priceResult, goldItemsResult, redItemsResult] = await Promise.allSettled([
            fetch('/api/prices'),
            fetch('/api/items/gold'),
            fetch('/api/items/red')
        ]);
        const priceResponse = priceResult.status === 'fulfilled' ? priceResult.value : null;
        const data = priceResponse ? await priceResponse.json() : {};
        goldPricePool = data.gold_prices || [];
        redPricePool = data.red_prices || [];
        goldDimensionPool = data.gold_dimensions || [];
        goldNamePool = data.gold_names || [];
        redDimensionPool = data.red_dimensions || [];
        redNamePool = data.red_names || [];
        const goldItemsResponse = goldItemsResult.status === 'fulfilled' ? goldItemsResult.value : null;
        const redItemsResponse = redItemsResult.status === 'fulfilled' ? redItemsResult.value : null;
        const goldItemsData = goldItemsResponse && goldItemsResponse.ok ? await goldItemsResponse.json() : null;
        const redItemsData = redItemsResponse && redItemsResponse.ok ? await redItemsResponse.json() : null;
        warehouseItemPools = {
            gold: Array.isArray(goldItemsData && goldItemsData.items) ? goldItemsData.items : goldPricePool.map((price, index) => ({
                price,
                name: goldNamePool[index] || '',
                dimension: goldDimensionPool[index] || null,
                size: data.gold_sizes ? data.gold_sizes[index] : null,
                has_image: false
            })),
            red: Array.isArray(redItemsData && redItemsData.items) ? redItemsData.items : (redPricePool.length > 0
                ? redPricePool.map((price, index) => ({
                    price,
                    name: redNamePool[index] || '',
                    dimension: redDimensionPool[index] || null,
                    size: data.red_sizes ? data.red_sizes[index] : null,
                    has_image: false
                }))
                : [])
        };
        
        const goldSelect = document.getElementById('gold_price_select');
        goldPricePool.forEach(p => {
            const opt = document.createElement('option');
            opt.value = p;
            opt.textContent = p.toLocaleString();
            goldSelect.appendChild(opt);
        });
        
        const redSelect = document.getElementById('red_price_select');
        const memoryRedSelect = document.getElementById('memory_price_select');
        
        const unknownOpt = document.createElement('option');
        unknownOpt.value = 'unknown';
        unknownOpt.textContent = '❓ 未知（计入件数）';
        redSelect.appendChild(unknownOpt);
        
        redPricePool.forEach(p => {
            const opt1 = document.createElement('option');
            opt1.value = p;
            opt1.textContent = p.toLocaleString();
            redSelect.appendChild(opt1);
            
            const opt2 = document.createElement('option');
            opt2.value = p;
            opt2.textContent = p.toLocaleString();
            memoryRedSelect.appendChild(opt2);
        });
        
        renderWarehouseRegions();
    } catch (error) {
        console.error('加载选项失败:', error);
    }
}

const SECTION_COLLAPSE_STORAGE_KEY = 'auction-section-collapse-state';
const SECTION_COLLAPSE_DEFAULTS = {
    gold: false,
    red: false,
    autoBid: false,
};

let sectionCollapseState = { ...SECTION_COLLAPSE_DEFAULTS };

function loadSectionCollapseState() {
    try {
        const raw = localStorage.getItem(SECTION_COLLAPSE_STORAGE_KEY);
        if (!raw) {
            return { ...SECTION_COLLAPSE_DEFAULTS };
        }
        const parsed = JSON.parse(raw);
        if (parsed && typeof parsed === 'object') {
            return {
                ...SECTION_COLLAPSE_DEFAULTS,
                gold: !!parsed.gold,
                red: !!parsed.red,
                autoBid: !!parsed.autoBid,
            };
        }
    } catch (error) {
        console.warn('读取折叠状态失败:', error);
    }
    return { ...SECTION_COLLAPSE_DEFAULTS };
}

function saveSectionCollapseState() {
    try {
        localStorage.setItem(SECTION_COLLAPSE_STORAGE_KEY, JSON.stringify(sectionCollapseState));
    } catch (error) {
        console.warn('保存折叠状态失败:', error);
    }
}

function getSectionCollapseKey(sectionKey) {
    if (sectionKey === 'autoBid') return 'autoBid';
    if (sectionKey === 'gold' || sectionKey === 'red') return sectionKey;
    return null;
}

function applySectionCollapseState(sectionKey) {
    const key = getSectionCollapseKey(sectionKey);
    if (!key) return;
    const body = document.getElementById(`${key === 'autoBid' ? 'auto-bid' : key}-section-body`);
    const button = document.getElementById(`${key === 'autoBid' ? 'auto-bid' : key}-section-toggle`);
    const collapsed = !!sectionCollapseState[key];
    if (body) {
        body.classList.toggle('is-collapsed', collapsed);
    }
    if (button) {
        button.textContent = collapsed ? '展开' : '收起';
        button.setAttribute('aria-expanded', collapsed ? 'false' : 'true');
    }
}

function toggleSectionCollapse(sectionKey) {
    const key = getSectionCollapseKey(sectionKey);
    if (!key) return;
    sectionCollapseState[key] = !sectionCollapseState[key];
    saveSectionCollapseState();
    applySectionCollapseState(key);
}

function initCollapsibleSections() {
    sectionCollapseState = loadSectionCollapseState();

    const sectionConfigs = [
        {
            key: 'gold',
            selector: '.gold-section',
            selectId: 'gold_price_select',
            selectHandler: addGoldPrice,
            removeButtonOnclick: 'addGoldPrice()',
        },
        {
            key: 'red',
            selector: '.red-section',
            selectId: 'red_price_select',
            selectHandler: addRedPrice,
            removeButtonOnclick: 'addRedPrice()',
        },
        {
            key: 'autoBid',
            selector: '.auto-bid-section',
        },
    ];

    sectionConfigs.forEach((config) => {
        const section = document.querySelector(config.selector);
        if (!section || section.dataset.collapseReady === '1') {
            applySectionCollapseState(config.key);
            return;
        }

        const title = section.querySelector('.section-title');
        if (!title) {
            return;
        }

        const head = document.createElement('div');
        head.className = 'section-head';
        section.insertBefore(head, title);
        head.appendChild(title);

        const toggleBtn = document.createElement('button');
        toggleBtn.type = 'button';
        toggleBtn.className = 'section-collapse-btn';
        toggleBtn.id = `${config.key === 'autoBid' ? 'auto-bid' : config.key}-section-toggle`;
        toggleBtn.setAttribute('aria-controls', `${config.key === 'autoBid' ? 'auto-bid' : config.key}-section-body`);
        toggleBtn.addEventListener('click', () => toggleSectionCollapse(config.key));
        head.appendChild(toggleBtn);

        const body = document.createElement('div');
        body.className = 'section-body';
        body.id = `${config.key === 'autoBid' ? 'auto-bid' : config.key}-section-body`;
        while (head.nextSibling) {
            body.appendChild(head.nextSibling);
        }
        section.appendChild(body);

        if (config.selectId && typeof config.selectHandler === 'function') {
            const select = section.querySelector(`#${config.selectId}`);
            if (select && !select.dataset.collapseBound) {
                select.addEventListener('change', config.selectHandler);
                select.dataset.collapseBound = '1';
            }
        }

        if (config.removeButtonOnclick) {
            section.querySelectorAll('button').forEach((button) => {
                if (button.getAttribute('onclick') === config.removeButtonOnclick) {
                    button.remove();
                }
            });
        }

        section.dataset.collapseReady = '1';
        applySectionCollapseState(config.key);
    });
}

// ========== 价格推荐 ==========
function suggestGoldPrice(input) {
    const suggestDiv = document.getElementById('gold_suggest');
    if (!input || input.length < 2) {
        suggestDiv.innerHTML = '';
        return;
    }
    const matches = goldPricePool.filter(p => String(p).includes(input)).slice(0, 5);
    suggestDiv.innerHTML = matches.map(p => 
        `<span class="suggest-item" onclick="fillGoldPrice(${p})">${p.toLocaleString()}</span>`
    ).join('');
}

function fillGoldPrice(price) {
    document.getElementById('gold_price_input').value = price;
    document.getElementById('gold_suggest').innerHTML = '';
}

function addGoldPriceManual() {
    const input = document.getElementById('gold_price_input').value.replace(/,/g, '').trim();
    if (!input) return;
    const price = parseInt(input);
    if (isNaN(price)) return;
    if (!goldPricePool.includes(price)) {
        alert(`价格 ${price.toLocaleString()} 不在金色价格池中`);
        return;
    }
    selectedGoldPrices.push(price);
    window.selectedGoldPrices = selectedGoldPrices;
    renderSelectedPrices('gold');
    document.getElementById('gold_price_input').value = '';
    document.getElementById('gold_suggest').innerHTML = '';
}

function suggestRedPrice(input) {
    const suggestDiv = document.getElementById('red_suggest');
    if (!input || input.length < 2) {
        suggestDiv.innerHTML = '';
        return;
    }
    const matches = redPricePool.filter(p => String(p).includes(input)).slice(0, 5);
    suggestDiv.innerHTML = matches.map(p => 
        `<span class="suggest-item" onclick="fillRedPrice(${p})">${p.toLocaleString()}</span>`
    ).join('');
}

function fillRedPrice(price) {
    document.getElementById('red_price_input').value = price;
    document.getElementById('red_suggest').innerHTML = '';
}

function addRedPriceManual() {
    const input = document.getElementById('red_price_input').value.replace(/,/g, '').trim();
    if (!input) return;
    const price = parseInt(input);
    if (isNaN(price)) return;
    selectedRedPrices.push(price);
    window.selectedRedPrices = selectedRedPrices;
    renderSelectedPrices('red');
    document.getElementById('red_price_input').value = '';
    document.getElementById('red_suggest').innerHTML = '';
}

function addRedUnknown() {
    selectedRedPrices.push('unknown');
    window.selectedRedPrices = selectedRedPrices;
    renderSelectedPrices('red');
}

// ========== 原有功能 ==========
function addGoldPrice() {
    const select = document.getElementById('gold_price_select');
    const price = select.value;
    if (!price) return;
    selectedGoldPrices.push(parseInt(price));
    window.selectedGoldPrices = selectedGoldPrices;
    renderSelectedPrices('gold');
    select.value = '';
}

function addRedPrice() {
    const select = document.getElementById('red_price_select');
    const value = select.value;
    if (!value) return;
    if (value === 'unknown') {
        selectedRedPrices.push('unknown');
    } else {
        selectedRedPrices.push(parseInt(value));
    }
    window.selectedRedPrices = selectedRedPrices;
    renderSelectedPrices('red');
    select.value = '';
}

function addBigRedPrice() {
    const input = document.getElementById('red_high_input');
    const value = input.value.trim();
    if (!value) return;
    const price = parseInt(value);
    if (isNaN(price) || price <= 1000000) {
        alert('请输入100万以上的红色价格');
        return;
    }
    selectedRedPrices.push(price);
    window.selectedRedPrices = selectedRedPrices;
    renderSelectedPrices('red');
    input.value = '';
}

function removePrice(type, index) {
    if (type === 'gold') {
        selectedGoldPrices.splice(index, 1);
        window.selectedGoldPrices = selectedGoldPrices;
        renderSelectedPrices('gold');
    } else {
        selectedRedPrices.splice(index, 1);
        window.selectedRedPrices = selectedRedPrices;
        renderSelectedPrices('red');
    }
}

function renderSelectedPrices(type) {
    const container = type === 'gold' 
        ? document.getElementById('gold_selected') 
        : document.getElementById('red_selected');
    const prices = type === 'gold' ? selectedGoldPrices : selectedRedPrices;
    
    if (prices.length === 0) {
        container.innerHTML = '<span style="color:#ccc;font-size:13px;">暂无选择</span>';
        return;
    }
    
    container.innerHTML = prices.map((p, i) => {
        if (p === 'unknown') {
            return `<span class="price-tag" style="background:#f0f0f0;color:#999;border:1px solid #ccc;">
                ❓ 未知 
                <span class="price-tag-remove" onclick="removePrice('${type}', ${i})">×</span>
            </span>`;
        }
        return `<span class="price-tag">
            ${Number(p).toLocaleString()} 
            <span class="price-tag-remove" onclick="removePrice('${type}', ${i})">×</span>
        </span>`;
    }).join('');
}

function setEmptyResults(extraLines) {
    const resultsDiv = document.getElementById('results');
    if (!resultsDiv) return;
    const lines = Array.isArray(extraLines) && extraLines.length > 0
        ? extraLines
        : ['请填写左侧参数后点击分析', '或点击一键扫描自动识别'];
    resultsDiv.innerHTML = `
        <div class="results-empty">
            <div class="results-empty-title">暂无分析结果</div>
            ${lines.map(line => `<div>${line}</div>`).join('')}
        </div>
    `;
}

function switchTab(tab) {
    document.querySelectorAll('.tab-btn').forEach(btn => btn.classList.remove('active'));
    document.querySelectorAll('.tab-content').forEach(content => content.classList.remove('active'));
    if (tab === 'analyze') {
        document.querySelectorAll('.tab-btn')[0].classList.add('active');
        document.getElementById('analyze-tab').classList.add('active');
        selectedGoldPrices = window.selectedGoldPrices || [];
        selectedRedPrices = window.selectedRedPrices || [];
        renderSelectedPrices('gold');
        renderSelectedPrices('red');
        renderWarehouseRegions();
    } else {
        document.querySelectorAll('.tab-btn')[1].classList.add('active');
        document.getElementById('memory-tab').classList.add('active');
        loadMemory();
    }
}

function resetForm() {
    document.getElementById('avg').value = '';
    document.getElementById('total_items').value = '0';
    document.getElementById('purple_count').value = '0';
    document.getElementById('gold_total_size').value = '0';
    document.getElementById('known_gold_count').value = '0';
    document.getElementById('known_red_count').value = '0';
    document.getElementById('double_gold').checked = false;
    document.getElementById('red_estimate_mode').value = 'neutral';
    document.getElementById('red_high_input').value = '';
    document.getElementById('gold_price_input').value = '';
    document.getElementById('red_price_input').value = '';
    document.getElementById('gold_suggest').innerHTML = '';
    document.getElementById('red_suggest').innerHTML = '';
    closeCountCombos();
    selectedGoldPrices = [];
    selectedRedPrices = [];
    window.selectedGoldPrices = [];
    window.selectedRedPrices = [];
    window.lastAnalyzeResult = null;
    lowestBidValue = null;
    updateLowestBid(null);
    clearWarehouseRegions();
    warehouseSelectionState.pending = null;
    window.ocrKnownGoldCountFromScreen = false;
    renderSelectedPrices('gold');
    renderSelectedPrices('red');
    setEmptyResults();
    document.getElementById('loading').style.display = 'none';
}

function applyOCRFields(fields) {
    if (!fields) return;
    const normalizeNumber = (value) => {
        if (value === undefined || value === null || value === '') return '';
        const raw = String(value).replace(/[，\s]/g, '');
        const match = raw.match(/\d[\d,]*(?:\.\d+)?/);
        return match ? match[0].replace(/,/g, '').replace(/\.$/, '') : raw;
    };
    if (fields.avg !== undefined && fields.avg !== null && fields.avg !== '') {
        document.getElementById('avg').value = normalizeNumber(fields.avg);
    }
    if (fields.total_items !== undefined && fields.total_items !== null && fields.total_items !== '') {
        document.getElementById('total_items').value = normalizeNumber(fields.total_items);
    }
    if (fields.purple_count !== undefined && fields.purple_count !== null && fields.purple_count !== '') {
        document.getElementById('purple_count').value = normalizeNumber(fields.purple_count);
    }
    if (fields.gold_total_size !== undefined && fields.gold_total_size !== null && fields.gold_total_size !== '') {
        document.getElementById('gold_total_size').value = normalizeNumber(fields.gold_total_size);
    }
    if (fields.gold_count !== undefined && fields.gold_count !== null && fields.gold_count !== '') {
        document.getElementById('known_gold_count').value = normalizeNumber(fields.gold_count);
        window.ocrKnownGoldCountFromScreen = true;
    }
}

function setLoadingState(message) {
    const loadingEl = document.getElementById('loading');
    if (!loadingEl) return;
    loadingEl.style.display = 'block';
    loadingEl.textContent = message || '识别中...';
}

function clearLoadingState() {
    const loadingEl = document.getElementById('loading');
    if (!loadingEl) return;
    loadingEl.style.display = 'none';
}

async function captureScreenBlob() {
    if (!navigator.mediaDevices || !navigator.mediaDevices.getDisplayMedia) {
        throw new Error('当前浏览器不支持屏幕捕获');
    }

    const stream = await navigator.mediaDevices.getDisplayMedia({
        video: { frameRate: 1 },
        audio: false
    });

    try {
        const video = document.createElement('video');
        video.srcObject = stream;
        video.muted = true;
        await video.play();
        await new Promise((resolve) => {
            if (video.videoWidth && video.videoHeight) {
                resolve();
                return;
            }
            video.onloadedmetadata = () => resolve();
        });

        const canvas = document.createElement('canvas');
        canvas.width = video.videoWidth || 1;
        canvas.height = video.videoHeight || 1;
        const ctx = canvas.getContext('2d');
        ctx.drawImage(video, 0, 0, canvas.width, canvas.height);

        const blob = await new Promise((resolve) => canvas.toBlob(resolve, 'image/png'));
        if (!blob) {
            throw new Error('截图失败');
        }
        return blob;
    } finally {
        stream.getTracks().forEach((track) => track.stop());
    }
}

async function ocrFillFromScreen() {
    setLoadingState('正在截取屏幕并识别 金色均价 / 总件数 / 紫色件数 ...');
    try {
        const blob = await captureScreenBlob();
        const formData = new FormData();
        formData.append('image', blob, 'screen.png');

        const response = await fetch('/api/ocr/screen', {
            method: 'POST',
            body: formData
        });
        const result = await response.json();
        if (!response.ok || result.error) {
            throw new Error(result.error || '识别失败');
        }

        const fields = result.fields || {};
        applyOCRFields(fields);
        const loadingEl = document.getElementById('loading');
        if (loadingEl) {
            loadingEl.style.display = 'block';
            loadingEl.textContent = '识别完成，已自动填充输入框';
            setTimeout(() => { loadingEl.style.display = 'none'; }, 1800);
        }
    } catch (error) {
        if (error && error.name === 'NotAllowedError') {
            return;
        }
        alert('屏幕识别失败: ' + error.message);
    } finally {
        clearLoadingState();
    }
}

function setBidStatus(message) {
    const statusEl = document.getElementById('bid_status');
    if (statusEl) {
        statusEl.textContent = message || '';
    }
}

function sleep(ms) {
    return new Promise(resolve => setTimeout(resolve, ms));
}

async function startAutoBid() {
    const amountInput = document.getElementById('bid_amount');
    const amount = Number(amountInput ? amountInput.value : '');
    if (!Number.isFinite(amount) || amount <= 0) {
        alert('请输入有效的出价金额');
        return;
    }

    setBidStatus('正在识别游戏屏幕并自动点击...');
    try {
        const response = await fetch('/api/auto_bid', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ amount: Math.floor(amount) })
        });
        const result = await response.json();
        if (!response.ok || !result.success) {
            throw new Error(result.error || '出价失败');
        }
        setBidStatus('出价完成');
    } catch (error) {
        setBidStatus('出价失败: ' + error.message);
        alert('出价失败: ' + error.message);
    }
}


function updateLowestBid(result) {
    const source = result || window.lastAnalyzeResult;
    const items = Array.isArray(source && source.results) ? source.results : [];
    const values = items
        .map(item => Number(item && item.total_value))
        .filter(value => Number.isFinite(value) && value > 0);
    const btn = document.getElementById('lowest-bid-btn');
    if (values.length === 0) {
        lowestBidValue = null;
        if (btn) {
            btn.textContent = '最低价';
        }
        return;
    }
    lowestBidValue = Math.min(...values);
    if (btn) {
        btn.textContent = `最低价 ${lowestBidValue.toLocaleString()}`;
    }
}

function fillBidWithLowest() {
    if (lowestBidValue == null) {
        alert('请先分析');
        return;
    }
    const input = document.getElementById('bid_amount');
    if (input) {
        input.value = String(lowestBidValue);
    }
}

function clearBidAmount() {
    const input = document.getElementById('bid_amount');
    if (input) {
        input.value = '';
        input.focus();
    }
}

function applyBidMultiplier(multiplier) {
    const input = document.getElementById('bid_amount');
    if (!input) return;
    const current = Number(input.value);
    if (!Number.isFinite(current) || current <= 0) {
        alert('请先输入出价金额');
        return;
    }
    input.value = String(Math.floor(current * multiplier));
    input.focus();
}

function applyBidIncrement(amount) {
    const input = document.getElementById('bid_amount');
    if (!input) return;
    const current = Number(input.value);
    if (!Number.isFinite(current) || current <= 0) {
        alert('请先输入出价金额');
        return;
    }
    input.value = String(Math.floor(current + amount));
    input.focus();
}

const CUSTOM_BID_CACHE_KEY = 'custom_bid_amounts_cache';
const LEGACY_CUSTOM_BID_STORAGE_KEY = 'custom_bid_amount';
const CUSTOM_BID_API_URL = '/api/custom_bids';
let customBidValues = Array.isArray(window.initialCustomBidValues) ? window.initialCustomBidValues.slice() : [];

function normalizeCustomBidValue(value) {
    const parsed = Number(value);
    if (!Number.isFinite(parsed) || parsed <= 0) {
        return null;
    }
    return String(Math.floor(parsed));
}

function readCustomBidCache() {
    const raw = localStorage.getItem(CUSTOM_BID_CACHE_KEY);
    const legacy = localStorage.getItem(LEGACY_CUSTOM_BID_STORAGE_KEY);
    let values = [];

    if (raw) {
        try {
            const parsed = JSON.parse(raw);
            if (Array.isArray(parsed)) {
                values = parsed.map(item => normalizeCustomBidValue(item)).filter(Boolean);
            }
        } catch (error) {
            console.warn('读取自定义金额缓存失败:', error);
        }
    }

    if (values.length === 0 && legacy) {
        const legacyValue = normalizeCustomBidValue(legacy);
        if (legacyValue) {
            values = [legacyValue];
        }
    }

    return Array.from(new Set(values));
}

function writeCustomBidCache(values) {
    const normalized = Array.from(new Set((values || [])
        .map(item => normalizeCustomBidValue(item))
        .filter(Boolean)));
    if (normalized.length > 0) {
        localStorage.setItem(CUSTOM_BID_CACHE_KEY, JSON.stringify(normalized));
    } else {
        localStorage.removeItem(CUSTOM_BID_CACHE_KEY);
    }
    localStorage.removeItem(LEGACY_CUSTOM_BID_STORAGE_KEY);
    return normalized;
}

function getCustomBidValues() {
    if (customBidValues.length === 0) {
        const cached = readCustomBidCache();
        if (cached.length > 0) {
            customBidValues = cached;
        }
    }
    return customBidValues.slice();
}

function setCustomBidValues(values, persist = true) {
    customBidValues = writeCustomBidCache(values);
    if (persist) {
        persistCustomBidValues(customBidValues);
    }
    renderCustomBidList();
    updateCustomBidButton();
    return customBidValues.slice();
}

function persistCustomBidValues(values) {
    if (!window.fetch) {
        return Promise.resolve();
    }
    return fetch(CUSTOM_BID_API_URL, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ values }),
        keepalive: true,
    }).catch((error) => {
        console.warn('保存自定义金额失败:', error);
    });
}

async function syncCustomBidValuesFromServer() {
    try {
        const response = await fetch(CUSTOM_BID_API_URL, { cache: 'no-store' });
        if (response.ok) {
            const result = await response.json();
            const serverValues = Array.isArray(result && result.values)
                ? result.values.map(item => normalizeCustomBidValue(item)).filter(Boolean)
                : [];
            if (serverValues.length > 0) {
                customBidValues = Array.from(new Set(serverValues));
                writeCustomBidCache(customBidValues);
            } else if (customBidValues.length === 0) {
                const cachedValues = readCustomBidCache();
                if (cachedValues.length > 0) {
                    customBidValues = cachedValues;
                    await persistCustomBidValues(customBidValues);
                }
            }
        }
    } catch (error) {
        console.warn('同步自定义金额失败:', error);
        if (customBidValues.length === 0) {
            customBidValues = readCustomBidCache();
        }
    }
    renderCustomBidList();
    updateCustomBidButton();
}

function renderCustomBidList() {
    const container = document.getElementById('custom_bid_list');
    if (!container) {
        return;
    }

    const values = getCustomBidValues();
    if (values.length === 0) {
        container.innerHTML = '<div class="custom-bid-empty">暂无已保存金额</div>';
        return;
    }

    container.innerHTML = values.map(value => `
        <div class="custom-bid-item">
            <button type="button" class="custom-bid-value" onclick="fillBidWithCustom('${value}')">${Number(value).toLocaleString()}</button>
            <button type="button" class="custom-bid-remove" onclick="deleteCustomBidValue('${value}')" title="删除" aria-label="删除 ${Number(value).toLocaleString()}">×</button>
        </div>
    `).join('');
}

function updateCustomBidButton() {
    const input = document.getElementById('custom_bid_amount');
    if (input && !input.value) {
        const values = getCustomBidValues();
        input.placeholder = values.length > 0 ? `已保存 ${values.length} 项，输入新金额继续保存` : '自定义金额，如 488888';
    }
}

function saveCustomBid() {
    const input = document.getElementById('custom_bid_amount');
    const value = normalizeCustomBidValue(input ? input.value : '');
    if (!value) {
        alert('请输入有效金额');
        return;
    }

    const values = getCustomBidValues();
    const nextValues = [value, ...values.filter(item => item !== value)];
    setCustomBidValues(nextValues, true);
    if (input) {
        input.value = '';
    }
}

function deleteCustomBidValue(value) {
    const normalized = normalizeCustomBidValue(value);
    if (!normalized) {
        return;
    }

    const values = getCustomBidValues().filter(item => item !== normalized);
    setCustomBidValues(values, true);
}

function deleteCustomBid() {
    const input = document.getElementById('custom_bid_amount');
    const normalized = normalizeCustomBidValue(input ? input.value : '');
    if (!normalized) {
        return;
    }
    deleteCustomBidValue(normalized);
    if (input) {
        input.value = '';
    }
}

function fillBidWithCustom(value) {
    let normalized = normalizeCustomBidValue(value);
    if (!normalized) {
        const input = document.getElementById('custom_bid_amount');
        normalized = normalizeCustomBidValue(input ? input.value : '');
    }
    if (!normalized) {
        const values = getCustomBidValues();
        normalized = values.length > 0 ? values[0] : null;
    }
    if (!normalized) {
        alert('请先保存自定义金额');
        return;
    }
    const input = document.getElementById('bid_amount');
    if (input) {
        input.value = normalized;
    }
}

async function analyze() {
    const avg = document.getElementById('avg').value;
    if (!avg) { alert('请输入金色均价'); return; }

    try {
        await priceOptionsReady;
    } catch (error) {
        console.warn('等待价格选项加载失败，继续执行分析:', error);
    }
    
    selectedGoldPrices = normalizePriceList(window.selectedGoldPrices || []);
    selectedRedPrices = normalizePriceList(window.selectedRedPrices || []);
    window.selectedGoldPrices = selectedGoldPrices.slice();
    window.selectedRedPrices = selectedRedPrices.slice();
    
    console.log('发送的gold_prices:', selectedGoldPrices);
    console.log('发送的red_prices:', selectedRedPrices);
    
    const data = {
        avg: avg,
        total_items: document.getElementById('total_items').value || '0',
        purple_count: document.getElementById('purple_count').value || '0',
        gold_total_size: document.getElementById('gold_total_size').value || '0',
        known_gold_count: document.getElementById('known_gold_count').value || '0',
        known_gold_count_from_ocr: !!window.ocrKnownGoldCountFromScreen,
        known_red_count: document.getElementById('known_red_count').value || '0',
        search_timeout: document.getElementById('search_timeout').value || '20',
        red_estimate_mode: document.getElementById('red_estimate_mode').value || 'neutral',
        gold_prices: selectedGoldPrices.slice(),
        red_prices: selectedRedPrices.slice(),
        gold_regions: (window.selectedGoldRegions || []).map(r => ({ width: r.width, height: r.height })),
        red_regions: [],
        unconfirmed_red_regions: (window.selectedRedRegions || [])
            .filter(r => (r.quality || r.kind) === 'red' && r.confirmedPrice === null)
            .map(r => ({
                width: r.width,
                height: r.height,
                candidate_prices: matchWarehouseCandidates('red', r.width, r.height).map(item => item.price)
            })),
        min_red: '0',
        double_gold: document.getElementById('double_gold').checked
    };
    
    const totalItems = parseInt(document.getElementById('total_items').value || '0', 10);
    const timeoutSec = parseInt(document.getElementById('search_timeout').value || '20', 10);
    const loadingEl = document.getElementById('loading');
    loadingEl.style.display = 'block';
    loadingEl.textContent = totalItems >= 8
        ? `⚠️ 计算量较大，超过 ${timeoutSec} 秒将自动截断，请耐心等待...`
        : '搜索中...';
    document.getElementById('results').innerHTML = '';
    setEmptyResults();
    
    try {
        const response = await fetch('/api/analyze', {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify(data)
        });
        const result = await response.json();
        window.lastAnalyzeResult = result;
        updateLowestBid(result);
        renderWarehouseRegions();
        document.getElementById('loading').style.display = 'none';
        
        const resultsDiv = document.getElementById('results');
        
        if (result.error) {
            resultsDiv.innerHTML = `<p style="text-align:center;margin-top:20px;color:#f44336;">错误: ${result.error}</p>`;
            return;
        }
        
        if (!result.results || result.results.length === 0) {
            updateLowestBid(null);
            const emptyLines = ['未找到匹配的金色组合', '请检查已知条件是否过多或过严'];
            if (result.warning) {
                emptyLines.push(result.warning);
            }
            setEmptyResults(emptyLines);
            return;
        }
        
        let html = `<p style="margin:15px 0;color:#666;font-size:14px;">未知红价参考: 记忆池动态模型（每件约 ${(result.unknown_red_mean||102000).toLocaleString()}） | 共 ${result.total} 种可能`;
        if (result.unknown_red_count > 0) {
            html += ` | <span style="color:#999;">❓ 未知红色: ${result.unknown_red_count}件</span>`;
        }
        if (result.gold_total_size) {
            html += ` | <span style="color:#2196F3;">📐 金色格子总数: ${result.gold_total_size}</span>`;
        }
        if (Number(result.unconfirmed_red_sum || 0) > 0) {
            html += ` | <span style="color:#E91E63;">未确认红色区域期望合计: ${Number(result.unconfirmed_red_sum).toLocaleString()}</span>`;
        }
        if (result.double_gold) html += ' | <span style="color:#ff9800;font-weight:bold;">🔄 超级加倍模式</span>';
        if (result.cached) html += ' | <span style="color:#4CAF50;">⚡缓存</span>';
        const redModeLabels = {
            conservative: '保守（25分位）',
            neutral: '中性（均值）',
            aggressive: '激进（75分位）'
        };
        html += ` | <span style="color:#2196F3;">红色估算模式: ${redModeLabels[result.red_estimate_mode] || '中性（均值）'}</span>`;
        html += '</p>';
        if (result.warning) {
            html += `<p style="margin:8px 0 12px;color:#ff9800;font-weight:bold;">${result.warning}</p>`;
        }
        if (result.results.some(r => r.is_estimated) && !result.results.some(r => !r.is_estimated)) {
            html += '<p style="margin:8px 0 12px;color:#ff9800;font-weight:bold;">未找到精确组合，以下为估算结果</p>';
        }
        html += '<table><thead><tr><th>金色件数</th><th>红色件数</th><th>估计总价值<br><span style="font-size:11px;font-weight:normal;">只包含金色和红色藏品</span></th><th>备注</th></tr></thead>';
        
        let exactRows = '';
        let estimatedRows = '';
        let estimatedCount = 0;
        result.results.forEach((r, index) => {
            const cls = r.is_estimated ? 'estimated' : 'exact';
            const note = r.is_estimated ? '估算' : '精确';
            const clickable = r.has_details ? `style="cursor:pointer;color:#2196F3;text-decoration:underline;" onclick="toggleCombos(${index})"` : '';
            let rowHtml = `<tr>
                <td ${clickable}><strong>${r.gold_count}</strong>${r.has_details ? ' 🔍' : ''}</td>
                <td><strong>${r.red_count}</strong></td>
                <td>约 ${r.total_value.toLocaleString()}<br><span style="color:#888;font-size:12px;">区间 ${(r.low_value || r.total_value).toLocaleString()} ~ ${(r.high_value || r.total_value).toLocaleString()}</span></td>
                <td class="${cls}">${note}</td>
            </tr>`;
            if (r.has_details && r.combos && r.combos.length > 0) {
                const title = r.is_truncated 
                    ? `金色组合详情（原始500种已截断，过滤后${r.combo_count}种）` 
                    : `金色组合详情（共${r.combo_count}种）`;
                rowHtml += `<tr id="combos-${index}" style="display:none;" class="combo-detail"><td colspan="4">
                    <strong style="font-size:13px;">${title}:</strong>
                    <div style="margin-top:8px;">`;
                r.combos.forEach((comboInfo, ci) => {
                    const prices = normalizeComboPrices(comboInfo);
                    const total = prices.reduce((a, b) => a + b, 0);
                    const sizeStr = comboInfo.size_str;
                    const totalSize = comboInfo.total_size;
                    rowHtml += `<div class="combo-item">
                        <span class="label">#${ci+1}</span> 
                        [${prices.length ? prices.join(', ') : (comboInfo.price_str || '无可显示价格')}]
                        <span style="color:#666;">总价: ${total.toLocaleString()}</span>
                        <span style="color:#888;">格子: ${sizeStr}=${totalSize}</span>
                    </div>`;
                });
                if (r.is_truncated) {
                    rowHtml += `<div class="combo-item" style="color:#ff9800;font-weight:bold;">⚠️ 原始组合超过500种已截断，过滤后剩余${r.combo_count}种</div>`;
                }
                rowHtml += '</div></td></tr>';
            } else if (r.has_details && r.is_estimated) {
                rowHtml += `<tr id="combos-${index}" style="display:none;" class="combo-detail"><td colspan="4">
                    <strong style="font-size:13px;">${r.gold_count}金估算说明：</strong>
                    <div style="margin-top:8px;color:#555;line-height:1.8;">
                        金色部分：${r.gold_count} 件 × 金色均价<br>
                        红色部分：${r.red_count} 件，按记忆池红价模型估算<br>
                        估值约：${r.total_value.toLocaleString()}（区间 ${(r.low_value||0).toLocaleString()} ~ ${(r.high_value||0).toLocaleString()}）<br>
                        ${ESTIMATED_GOLD_CUTOFF + 1} 件以上只做估算，不展示具体组合。
                    </div>
                </td></tr>`;
            }
            if (r.is_estimated) {
                estimatedRows += rowHtml;
                estimatedCount += 1;
            } else {
                exactRows += rowHtml;
            }
        });
        html += `<tbody id="exact-results-body">${exactRows}</tbody>`;
        if (estimatedRows) {
            const estimatedOpen = exactRows.length === 0;
            html += `<tbody id="extra-estimate-head">
                <tr>
                    <td colspan="4" style="cursor:pointer;text-align:left;color:#2196F3;font-weight:bold;" onclick="toggleExtraEstimate()">
                        <span id="extra-estimate-arrow">${estimatedOpen ? '▼' : '▶'}</span> 金色 ${ESTIMATED_GOLD_CUTOFF + 1} 件以上估算结果（共 ${estimatedCount} 条）
                    </td>
                </tr>
            </tbody>`;
            html += `<tbody id="extra-estimate-body" style="display:${estimatedOpen ? 'table-row-group' : 'none'};">${estimatedRows}</tbody>`;
        }
        html += '</table>';
        if (result.timeout) {
            html += '<p style="text-align:center;margin-top:12px;color:#ff9800;font-weight:bold;">⚠️ 搜索超过设定时间，后续组合已自动截断</p>';
        }
        resultsDiv.innerHTML = html;
    } catch (error) {
        document.getElementById('loading').style.display = 'none';
        alert('请求失败: ' + error.message);
    }
}

function toggleCombos(index) {
    const row = document.getElementById(`combos-${index}`);
    if (row) row.style.display = row.style.display === 'none' ? 'table-row' : 'none';
}

function toggleExtraEstimate() {
    const body = document.getElementById('extra-estimate-body');
    const arrow = document.getElementById('extra-estimate-arrow');
    if (!body || !arrow) return;
    if (body.style.display === 'none') {
        body.style.display = 'table-row-group';
        arrow.textContent = '▼';
    } else {
        body.style.display = 'none';
        arrow.textContent = '▶';
    }
}

function toggleMemoryList() {
    const list = document.getElementById('memory-list');
    const icon = document.getElementById('memory-collapse-icon');
    if (list) {
        if (list.style.display === 'none') {
            list.style.display = 'block';
            icon.textContent = '▼';
        } else {
            list.style.display = 'none';
            icon.textContent = '▶';
        }
    }
}

// ========== 饼图 ==========
function renderPieChart(priceCounts) {
    Object.keys(window).forEach(key => {
        if (key.startsWith('pieState_')) {
            delete window[key];
        }
    });
    const container = document.getElementById('pie-chart-container');
    if (!container) return;
    
    const entries = Object.entries(priceCounts);
    const total = entries.reduce((sum, [, count]) => sum + count, 0);
    
    if (total === 0) {
        container.innerHTML = '<p style="text-align:center;color:var(--muted);">无数据</p>';
        return;
    }
    
    const colors = [
        '#F8BBD0', '#BBDEFB', '#FFF9C4', '#C8E6C9', '#D1C4E9',
        '#FFE0B2', '#B2EBF2', '#DCEDC8', '#F0F4C3', '#FFCCBC',
        '#E1BEE7', '#B3E5FC', '#C5E1A5', '#FFE082', '#A5D6A7',
        '#EF9A9A', '#80CBC4', '#CE93D8', '#90CAF9', '#FFCC80',
        '#A5D6A7', '#F48FB1', '#81D4FA', '#C5E1A5', '#FFAB91'
    ];
    
    entries.sort((a, b) => b[1] - a[1]);
    
    const size = 400;
    const center = size / 2;
    const radius = center - 15;
    const hoverOffset = 15;
    const tooltipId = 'pie-' + Date.now();
    
    function generateSVG(hoverIdx) {
        let paths = '';
        let startAngle = -Math.PI / 2;
        entries.forEach(([, count], i) => {
            const angle = (count / total) * 2 * Math.PI;
            const endAngle = startAngle + angle;
            const midAngle = (startAngle + endAngle) / 2;
            let ox = 0, oy = 0;
            if (i === hoverIdx) {
                ox = hoverOffset * Math.cos(midAngle);
                oy = hoverOffset * Math.sin(midAngle);
            }
            const cx = center + ox, cy = center + oy;
            const x1 = cx + radius * Math.cos(startAngle);
            const y1 = cy + radius * Math.sin(startAngle);
            const x2 = cx + radius * Math.cos(endAngle);
            const y2 = cy + radius * Math.sin(endAngle);
            const largeArc = angle > Math.PI ? 1 : 0;
            paths += `<path d="M ${cx} ${cy} L ${x1} ${y1} A ${radius} ${radius} 0 ${largeArc} 1 ${x2} ${y2} Z" fill="${colors[i % colors.length]}" style="stroke:var(--chart-stroke);stroke-width:2;transition:all .3s ease;${i===hoverIdx?'filter:brightness(.9);':''}"/>`;
            startAngle = endAngle;
        });
        return paths;
    }
    
    function generateLegend(hoverIdx) {
        let html = '';
        entries.forEach(([price, count], i) => {
            const pct = ((count/total)*100).toFixed(1);
            const h = i === hoverIdx;
            html += `<div
                style="display:flex;align-items:center;gap:10px;font-size:${h?'18px':'16px'};margin-bottom:10px;white-space:nowrap;padding:8px 10px;border-radius:8px;cursor:pointer;transition:all .3s ease;${h?'background:var(--chart-hover-bg);':''}"
                onmouseenter="pieLegendHover('${tooltipId}',${i})"
                onmouseleave="pieLegendHover('${tooltipId}',-1)"
                onclick="pieLegendClick('${tooltipId}',${i})">
                <span style="width:${h?'22px':'18px'};height:${h?'22px':'18px'};border-radius:5px;background:${colors[i%colors.length]};display:inline-block;flex-shrink:0;"></span>
                <span style="font-weight:bold;color:var(--ink);min-width:80px;">${Number(price).toLocaleString()}</span>
                <span style="color:var(--muted);">${formatMaybeDecimal(count)}次</span>
                <span style="color:var(--muted);font-size:${h?'16px':'14px'};">(${pct}%)</span>
            </div>`;
        });
        return html;
    }
    
    container.innerHTML = `
        <div style="display:flex;align-items:center;justify-content:center;gap:50px;flex-wrap:nowrap;padding:25px;position:relative;overflow-x:auto;">
            <div id="${tooltipId}-pie" style="width:${size}px;height:${size}px;flex-shrink:0;position:relative;cursor:default;">
                <svg id="${tooltipId}-svg" width="${size}" height="${size}">${generateSVG(-1)}</svg>
            </div>
            <div id="${tooltipId}-tooltip" style="position:absolute;display:none;background:var(--tooltip-bg);color:var(--tooltip-fg);padding:10px 15px;border-radius:8px;font-size:14px;pointer-events:none;z-index:100;"></div>
            <div id="${tooltipId}-legend" style="max-height:400px;overflow-y:auto;padding:15px 20px;background:var(--surface-2);border-radius:10px;min-width:280px;flex-shrink:0;">${generateLegend(-1)}</div>
        </div>`;
    
    const state = { 
        id: tooltipId,
        entries, total, colors, center, radius, hoverOffset,
        svg: document.getElementById(tooltipId + '-svg'),
        legend: document.getElementById(tooltipId + '-legend'),
        tooltip: document.getElementById(tooltipId + '-tooltip'),
        pie: document.getElementById(tooltipId + '-pie'),
        currentHover: -1
    };
    window['pieState_' + tooltipId] = state;
    
    function updateHover(idx) {
        if (idx !== state.currentHover) {
            state.currentHover = idx;
            state.svg.innerHTML = generateSVG(idx);
            state.legend.innerHTML = generateLegend(idx);
        }
    }
    
    state.pie.addEventListener('mousemove', (e) => {
        const rect = state.pie.getBoundingClientRect();
        const x = e.clientX - rect.left - rect.width/2;
        const y = e.clientY - rect.top - rect.height/2;
        let angle = Math.atan2(x, -y) * 180 / Math.PI;
        if (angle < 0) angle += 360;
        const pct = angle / 360 * 100;
        let cum = 0, found = -1;
        for (let i = 0; i < entries.length; i++) {
            const p = (entries[i][1] / total) * 100;
            if (pct >= cum && pct < cum + p) { found = i; break; }
            cum += p;
        }
        if (found >= 0) {
            updateHover(found);
            state.tooltip.innerHTML = `<strong>${Number(entries[found][0]).toLocaleString()}</strong><br>${entries[found][1]}次 (${((entries[found][1]/total)*100).toFixed(1)}%)`;
            state.tooltip.style.display = 'block';
            state.tooltip.style.left = (e.clientX - rect.left + 20) + 'px';
            state.tooltip.style.top = (e.clientY - rect.top - 10) + 'px';
        }
    });
    state.pie.addEventListener('mouseleave', () => {
        state.tooltip.style.display = 'none';
        updateHover(-1);
    });
}

window.pieLegendHover = function(id, idx) {
    const s = window['pieState_' + id];
    if (!s) return;
    s.currentHover = idx;
    s.svg.innerHTML = generateSVGFor(s, idx);
    s.legend.innerHTML = generateLegendFor(s, idx);
};

window.pieLegendClick = function(id, idx) {
    const s = window['pieState_' + id];
    if (!s) return;
    s.currentHover = idx;
    s.svg.innerHTML = generateSVGFor(s, idx);
    s.legend.innerHTML = generateLegendFor(s, idx);
    setTimeout(() => { 
        s.currentHover = -1; 
        s.svg.innerHTML = generateSVGFor(s, -1); 
        s.legend.innerHTML = generateLegendFor(s, -1); 
    }, 800);
};

function generateSVGFor(s, hoverIdx) {
    let paths = '';
    let startAngle = -Math.PI / 2;
    s.entries.forEach(([, count], i) => {
        const angle = (count / s.total) * 2 * Math.PI;
        const endAngle = startAngle + angle;
        const midAngle = (startAngle + endAngle) / 2;
        let ox = 0, oy = 0;
        if (i === hoverIdx) { ox = s.hoverOffset * Math.cos(midAngle); oy = s.hoverOffset * Math.sin(midAngle); }
        const cx = s.center + ox, cy = s.center + oy;
        const x1 = cx + s.radius * Math.cos(startAngle);
        const y1 = cy + s.radius * Math.sin(startAngle);
        const x2 = cx + s.radius * Math.cos(endAngle);
        const y2 = cy + s.radius * Math.sin(endAngle);
        const largeArc = angle > Math.PI ? 1 : 0;
        paths += `<path d="M ${cx} ${cy} L ${x1} ${y1} A ${s.radius} ${s.radius} 0 ${largeArc} 1 ${x2} ${y2} Z" fill="${s.colors[i%s.colors.length]}" style="stroke:var(--chart-stroke);stroke-width:2;transition:all .3s ease;${i===hoverIdx?'filter:brightness(.9);':''}"/>`;
        startAngle = endAngle;
    });
    return paths;
}

function generateLegendFor(s, hoverIdx) {
    let html = '';
    s.entries.forEach(([price, count], i) => {
        const pct = ((count/s.total)*100).toFixed(1);
        const h = i === hoverIdx;
        html += `<div style="display:flex;align-items:center;gap:10px;font-size:${h?'18px':'16px'};margin-bottom:10px;white-space:nowrap;padding:8px 10px;border-radius:8px;cursor:pointer;transition:all .3s ease;${h?'background:var(--chart-hover-bg);':''}"
            onmouseenter="pieLegendHover('${s.id}',${i})"
            onmouseleave="pieLegendHover('${s.id}',-1)"
            onclick="pieLegendClick('${s.id}',${i})">
            <span style="width:${h?'22px':'18px'};height:${h?'22px':'18px'};border-radius:5px;background:${s.colors[i%s.colors.length]};display:inline-block;flex-shrink:0;"></span>
            <span style="font-weight:bold;color:var(--ink);min-width:80px;">${Number(price).toLocaleString()}</span>
            <span style="color:var(--muted);">${formatMaybeDecimal(count)}次</span>
            <span style="color:var(--muted);font-size:${h?'16px':'14px'};">(${pct}%)</span>
        </div>`;
    });
    return html;
}

// ========== 记忆池 ==========
const MEMORY_RECORD_BATCH = 50;
const memoryGroupUiState = window.memoryGroupUiState || {};
window.memoryGroupUiState = memoryGroupUiState;
window.memoryState = window.memoryState || {
    groups: [],
    activeGroups: [],
    currentGroup: '',
    totalRecords: 0,
    data: null,
};
let undoBannerTimer = null;

function formatMaybeDecimal(value) {
    const num = Number(value);
    if (!Number.isFinite(num)) return '0';
    return Math.abs(num - Math.round(num)) < 1e-6 ? String(Math.round(num)) : num.toFixed(2);
}

function showUndoBanner(message) {
    const banner = document.getElementById('undo-banner');
    if (!banner) return;
    if (undoBannerTimer) {
        clearTimeout(undoBannerTimer);
        undoBannerTimer = null;
    }
    banner.innerHTML = `
        <span>${escapeHtml(message || '已删除')}</span>
        <div class="undo-banner-actions">
            <button class="btn-sm" onclick="undoLastMemoryDelete()">撤销</button>
            <button class="btn-sm" onclick="hideUndoBanner()">关闭</button>
        </div>
    `;
    banner.style.display = 'flex';
    undoBannerTimer = setTimeout(() => hideUndoBanner(), 9000);
}

function hideUndoBanner() {
    const banner = document.getElementById('undo-banner');
    if (!banner) return;
    banner.style.display = 'none';
    banner.innerHTML = '';
    if (undoBannerTimer) {
        clearTimeout(undoBannerTimer);
        undoBannerTimer = null;
    }
}

async function undoLastMemoryDelete() {
    try {
        const res = await fetch('/api/memory/undo', { method: 'POST' });
        const result = await res.json();
        if (!res.ok) throw new Error(result.error || '撤销失败');
        hideUndoBanner();
        await loadMemory();
    } catch (e) {
        alert(e.message || '撤销失败');
    }
}

function ensureMemoryGroupUiState(group) {
    const existing = memoryGroupUiState[group.name] || {};
    const next = {
        expanded: typeof existing.expanded === 'boolean' ? existing.expanded : !!group.current || !!group.active,
        visibleCount: Number.isFinite(existing.visibleCount) && existing.visibleCount > 0
            ? existing.visibleCount
            : MEMORY_RECORD_BATCH,
    };
    if (!memoryGroupUiState[group.name]) {
        memoryGroupUiState[group.name] = next;
    } else {
        memoryGroupUiState[group.name].expanded = next.expanded;
        memoryGroupUiState[group.name].visibleCount = next.visibleCount;
    }
    return memoryGroupUiState[group.name];
}

function renderMemoryRecord(groupName, record, index) {
    const prices = Array.isArray(record.prices) ? record.prices : [];
    const priceText = prices.length ? prices.map((p) => Number(p).toLocaleString()).join(', ') : '无';
    return `<div class="memory-record-item">
        <div class="memory-record-main">
            <span class="memory-record-index">#${index + 1}</span>
            <span class="memory-record-prices">${escapeHtml(priceText)}</span>
            <span class="memory-record-time">${escapeHtml(record.time || '')}</span>
        </div>
        <div class="memory-record-actions">
            <button class="btn-sm" onclick='editMemory(${JSON.stringify(groupName)}, ${index})'>修改</button>
            <button class="btn-delete btn-sm" onclick='deleteMemory(${JSON.stringify(groupName)}, ${index})'>删除</button>
        </div>
    </div>`;
}

function renderMemoryGroupCard(group) {
    const records = Array.isArray(group.auctions) ? group.auctions : [];
    const state = ensureMemoryGroupUiState(group);
    const currentBadge = group.current ? '<span class="memory-badge current-badge">当前</span>' : '';
    const activeBadge = group.active ? '<span class="memory-badge active-badge">激活</span>' : '<span class="memory-badge inactive-badge">未激活</span>';
    const orderedRecords = records
        .map((record, index) => ({ record, index }))
        .reverse();
    const visibleRecords = state.expanded ? orderedRecords.slice(0, state.visibleCount) : [];
    const moreButton = state.expanded && records.length > state.visibleCount
        ? `<button class="btn-secondary btn-sm memory-load-more" onclick='loadMoreMemoryGroupRecords(${JSON.stringify(group.name)})'>加载更多 (${Math.min(state.visibleCount, records.length)}/${records.length})</button>`
        : '';
    const recordList = state.expanded
        ? (visibleRecords.length
            ? visibleRecords.map(({ record, index }) => renderMemoryRecord(group.name, record, index)).join('') + moreButton
            : '<div class="memory-empty">该组暂无记录</div>')
        : '<div class="memory-collapsed-hint">点击「展开记录」查看该组明细</div>';

    return `<div class="memory-group-card ${group.active ? 'is-active' : 'is-inactive'} ${group.current ? 'is-current' : ''}">
        <div class="memory-group-top">
            <div class="memory-group-title-line">
                <span class="memory-group-name">${escapeHtml(group.name)}</span>
                ${currentBadge}
                ${activeBadge}
            </div>
            <div class="memory-group-top-actions">
                <button class="btn-sm" onclick='toggleMemoryGroupExpanded(${JSON.stringify(group.name)})'>${state.expanded ? '收起记录' : '展开记录'}${records.length ? ` (${records.length})` : ''}</button>
                <label class="checkbox-label memory-active-toggle">
                    <input type="checkbox" ${group.active ? 'checked' : ''} onchange='toggleMemoryGroupActive(${JSON.stringify(group.name)}, this.checked)'>
                    <span>参与分析</span>
                </label>
            </div>
        </div>
        <div class="memory-group-meta">
            <span>记录 ${group.record_count || 0}</span>
            <span>权重 ${formatMaybeDecimal(group.weight)}</span>
            <span>创建 ${escapeHtml(group.created || '')}</span>
        </div>
        <div class="memory-group-actions">
            <button class="btn-sm" onclick='setCurrentMemoryGroup(${JSON.stringify(group.name)})'>设为当前</button>
            <button class="btn-sm" onclick='renameMemoryGroup(${JSON.stringify(group.name)})'>重命名</button>
            <button class="btn-delete btn-sm" onclick='deleteMemoryGroup(${JSON.stringify(group.name)})'>删除组</button>
        </div>
        <div class="memory-group-weight-row">
            <label>权重
                <input type="number" min="0" max="10" step="0.1" value="${Number(group.weight || 0).toFixed(2)}" onchange='updateMemoryGroupWeight(${JSON.stringify(group.name)}, this.value)'>
            </label>
        </div>
        <div class="memory-group-body ${state.expanded ? 'is-expanded' : 'is-collapsed'}">
            ${recordList}
        </div>
    </div>`;
}

function populateMemoryGroupSelect(groups, currentGroup) {
    const select = document.getElementById('memory_group_select');
    if (!select) return;
    const currentValue = currentGroup || select.value || '';
    select.innerHTML = groups.map((group) => {
        const suffix = group.current ? '（当前）' : '';
        return `<option value="${escapeHtml(group.name)}">${escapeHtml(group.name)}${suffix} · ${group.record_count || 0}条</option>`;
    }).join('');
    const fallbackValue = currentValue && groups.some((group) => group.name === currentValue)
        ? currentValue
        : (groups[0] ? groups[0].name : '');
    select.value = fallbackValue;
}

function renderMemoryContent(data) {
    const content = document.getElementById('memory-content');
    if (!content) return;
    const groups = Array.isArray(data.groups) ? data.groups : [];
    const activeGroups = Array.isArray(data.active_groups) ? data.active_groups : [];
    const currentGroup = data.current_group || (groups[0] ? groups[0].name : '');
    window.memoryState = {
        groups,
        activeGroups,
        currentGroup,
        totalRecords: Number(data.total_auctions || 0),
        data,
    };
    populateMemoryGroupSelect(groups, currentGroup);

    const summaryHtml = `
        <div class="memory-summary">
            <div><strong>${Number(data.total_auctions || 0)}</strong> 条记录</div>
            <div><strong>${activeGroups.length}</strong> 个激活组</div>
            <div>混合红均价：<strong>${Number(data.mixed_red_mean || 0).toLocaleString()}</strong></div>
        </div>
    `;

    const groupListHtml = groups.length
        ? groups.map((group) => renderMemoryGroupCard(group)).join('')
        : '<div class="memory-empty">暂无记忆组</div>';

    content.innerHTML = `
        ${summaryHtml}
        <div class="memory-chart-title">📊 激活组混合分布</div>
        <div class="chart-container" id="pie-chart-container"></div>
        <div class="memory-group-list">${groupListHtml}</div>
    `;
    setTimeout(() => renderPieChart(data.mixed_price_counts || {}), 100);
}

async function loadMemory() {
    try {
        const res = await fetch('/api/memory');
        const data = await res.json();
        renderMemoryContent(data);
    } catch (e) {
        console.error('加载记忆池失败:', e);
    }
}

function addMemoryFromSelect() {
    const groupSelect = document.getElementById('memory_group_select');
    const priceSelect = document.getElementById('memory_price_select');
    const groupName = (groupSelect && groupSelect.value) || window.memoryState.currentGroup || '';
    const price = priceSelect ? priceSelect.value : '';
    if (!groupName) { alert('请选择记忆组'); return; }
    if (!price) { alert('请选择红色价格'); return; }
    addMemory([parseInt(price, 10)], groupName);
}

async function addMemory(prices, groupName) {
    try {
        console.log('[DEBUG] addMemory called', prices, groupName);
        const res = await fetch('/api/memory/add', {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({prices: prices, group_name: groupName})
        });
        console.log('[DEBUG] response status:', res.status);
        const result = await res.json().catch(() => ({}));
        console.log('[DEBUG] response body:', result);
        if (!res.ok) {
            throw new Error(result.error || '添加失败');
        }
        await loadMemory();
    } catch (e) {
        alert('请求失败: ' + e.message);
    }
}

async function createMemoryGroup() {
    const input = document.getElementById('new_group_name');
    const name = input ? input.value.trim() : '';
    if (!name) { alert('请输入组名'); return; }
    try {
        const res = await fetch('/api/memory/groups', {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({name, active: true})
        });
        const result = await res.json();
        if (!res.ok) throw new Error(result.error || '新建失败');
        if (input) input.value = '';
        await loadMemory();
    } catch (e) {
        alert(e.message || '新建失败');
    }
}

async function setCurrentMemoryGroup(groupName) {
    if (!groupName) return;
    try {
        const res = await fetch('/api/memory/current', {
            method: 'PUT',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({group_name: groupName})
        });
        const result = await res.json();
        if (!res.ok) throw new Error(result.error || '切换失败');
        await loadMemory();
    } catch (e) {
        alert(e.message || '切换失败');
    }
}

async function toggleMemoryGroupActive(groupName, active) {
    try {
        const res = await fetch(`/api/memory/groups/${encodeURIComponent(groupName)}/active`, {
            method: 'PUT',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({active})
        });
        const result = await res.json();
        if (!res.ok) throw new Error(result.error || '更新失败');
        await loadMemory();
    } catch (e) {
        alert(e.message || '更新失败');
    }
}

async function updateMemoryGroupWeight(groupName, weight) {
    try {
        const res = await fetch(`/api/memory/groups/${encodeURIComponent(groupName)}/weight`, {
            method: 'PUT',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({weight})
        });
        const result = await res.json();
        if (!res.ok) throw new Error(result.error || '更新失败');
        await loadMemory();
    } catch (e) {
        alert(e.message || '更新失败');
    }
}

async function renameMemoryGroup(groupName) {
    const nextName = prompt('输入新的记忆组名称：', groupName);
    if (!nextName) return;
    try {
        const res = await fetch(`/api/memory/groups/${encodeURIComponent(groupName)}/rename`, {
            method: 'PUT',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({name: nextName.trim()})
        });
        const result = await res.json();
        if (!res.ok) throw new Error(result.error || '重命名失败');
        await loadMemory();
    } catch (e) {
        alert(e.message || '重命名失败');
    }
}

async function deleteMemoryGroup(groupName) {
    const groups = Array.isArray(window.memoryState.groups) ? window.memoryState.groups : [];
    const warning = groups.length <= 1 ? '删除最后一个组后，系统会自动创建空默认组 v1.3。' : '';
    if (!confirm(`${warning}确认删除记忆组「${groupName}」？`)) return;
    try {
        const res = await fetch(`/api/memory/groups/${encodeURIComponent(groupName)}`, {method: 'DELETE'});
        const result = await res.json();
        if (!res.ok) throw new Error(result.error || '删除失败');
        await loadMemory();
        if (result.undo_available) {
            showUndoBanner(result.undo_message || result.notice || '已删除记忆组，点击撤销可恢复');
        }
    } catch (e) {
        alert(e.message || '删除失败');
    }
}

async function deleteMemory(groupName, idx) {
    if (!confirm('确认删除？')) return;
    try {
        const res = await fetch(`/api/memory/delete/${encodeURIComponent(groupName)}/${idx}`, {method: 'DELETE'});
        const result = await res.json();
        if (!res.ok) throw new Error(result.error || '删除失败');
        await loadMemory();
        if (result.undo_available) {
            showUndoBanner(result.undo_message || '已删除记录，点击撤销可恢复');
        }
    } catch (e) {
        alert(e.message || '删除失败');
    }
}

async function editMemory(groupName, idx) {
    const np = prompt('输入修改后的价格列表（逗号分隔）:');
    if (!np) return;
    try {
        const res = await fetch(`/api/memory/edit/${encodeURIComponent(groupName)}/${idx}`, {
            method: 'PUT',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({prices: np})
        });
        const result = await res.json();
        if (!res.ok) throw new Error(result.error || '修改失败');
        await loadMemory();
    } catch (e) {
        alert(e.message || '修改失败');
    }
}

async function updateWeights() {
    if (!confirm('确认更新权重？')) return;
    try {
        const res = await fetch('/api/weights/update', {method: 'POST'});
        const result = await res.json();
        if (!res.ok) throw new Error(result.error || '请求失败');
        alert(`权重已更新！红色均价: ${Number(result.red_mean || 0).toLocaleString()}`);
        await loadMemory();
    } catch (e) {
        alert(e.message || '请求失败');
    }
}

function toggleMemoryGroupExpanded(groupName) {
    const state = memoryGroupUiState[groupName] || { expanded: false, visibleCount: MEMORY_RECORD_BATCH };
    state.expanded = !state.expanded;
    if (!Number.isFinite(state.visibleCount) || state.visibleCount <= 0) {
        state.visibleCount = MEMORY_RECORD_BATCH;
    }
    memoryGroupUiState[groupName] = state;
    if (window.memoryState && window.memoryState.data) {
        renderMemoryContent(window.memoryState.data);
    }
}

function loadMoreMemoryGroupRecords(groupName) {
    const state = memoryGroupUiState[groupName] || { expanded: true, visibleCount: MEMORY_RECORD_BATCH };
    state.expanded = true;
    state.visibleCount = Math.max(MEMORY_RECORD_BATCH, (Number(state.visibleCount) || MEMORY_RECORD_BATCH) + MEMORY_RECORD_BATCH);
    memoryGroupUiState[groupName] = state;
    if (window.memoryState && window.memoryState.data) {
        renderMemoryContent(window.memoryState.data);
    }
}

// ========== 主题 / 置顶按钮（可拖动，限制范围，跟手） ==========
function clampPosition(x, y, btn) {
    const btnWidth = btn.offsetWidth || 34;
    const btnHeight = btn.offsetHeight || 34;
    const margin = 4;
    const maxX = window.innerWidth - btnWidth - margin;
    const maxY = window.innerHeight - btnHeight - margin;
    return {
        x: Math.max(margin, Math.min(x, maxX)),
        y: Math.max(margin, Math.min(y, maxY))
    };
}

function anchorButtonToCurrentPosition(btn) {
    if (!btn) return;
    const rect = btn.getBoundingClientRect();
    const pos = clampPosition(rect.left, rect.top, btn);
    btn.style.left = pos.x + 'px';
    btn.style.top = pos.y + 'px';
    btn.style.right = 'auto';
    btn.style.bottom = 'auto';
}

function repositionDraggableButton(btnId) {
    const btn = document.getElementById(btnId);
    if (!btn) return;
    anchorButtonToCurrentPosition(btn);
}

function initDraggableButton(btnId, onClick) {
    const btn = document.getElementById(btnId);
    if (!btn || draggableButtonStates[btnId]) return;

    const state = {
        dragging: false,
        dragDistance: 0,
        mouseDownPos: { x: 0, y: 0 },
        dragOffset: { x: 0, y: 0 },
        framePending: false,
        onClick: onClick
    };
    draggableButtonStates[btnId] = state;

    btn.addEventListener('mousedown', function(e) {
        state.dragging = true;
        state.dragDistance = 0;
        state.mouseDownPos.x = e.clientX;
        state.mouseDownPos.y = e.clientY;
        const rect = btn.getBoundingClientRect();
        state.dragOffset.x = e.clientX - rect.left;
        state.dragOffset.y = e.clientY - rect.top;
        e.preventDefault();
        e.stopPropagation();
    });

    document.addEventListener('mousemove', function(e) {
        if (!state.dragging) return;

        state.dragDistance = Math.max(
            Math.abs(e.clientX - state.mouseDownPos.x),
            Math.abs(e.clientY - state.mouseDownPos.y)
        );

        const currentBtn = document.getElementById(btnId);
        if (!currentBtn) return;
        if (state.framePending) return;
        state.framePending = true;

        const clientX = e.clientX;
        const clientY = e.clientY;
        requestAnimationFrame(() => {
            state.framePending = false;
            const newX = clientX - state.dragOffset.x;
            const newY = clientY - state.dragOffset.y;
            const pos = clampPosition(newX, newY, currentBtn);
            currentBtn.style.left = pos.x + 'px';
            currentBtn.style.top = pos.y + 'px';
            currentBtn.style.right = 'auto';
            currentBtn.style.bottom = 'auto';
        });
    });

    document.addEventListener('mouseup', function() {
        if (state.dragging && state.dragDistance < 5 && typeof state.onClick === 'function') {
            Promise.resolve(state.onClick()).catch((error) => {
                console.error(error);
            });
        }
        state.dragging = false;
    });

    anchorButtonToCurrentPosition(btn);
}

function getStoredTheme() {
    try {
        const stored = localStorage.getItem(THEME_STORAGE_KEY);
        if (stored === 'dark' || stored === 'light') {
            return stored;
        }
    } catch (error) {
        return null;
    }
    return null;
}

function updateThemeButton() {
    const btn = document.getElementById('theme-btn');
    if (!btn) return;
    const theme = document.documentElement.dataset.theme === 'dark' ? 'dark' : 'light';
    btn.textContent = theme === 'dark' ? '☀️' : '🌙';
    btn.title = theme === 'dark' ? '切换到日间模式' : '切换到夜间模式';
}

function applyTheme(theme, persist = true) {
    const nextTheme = theme === 'dark' ? 'dark' : 'light';
    currentTheme = nextTheme;
    document.documentElement.dataset.theme = nextTheme;
    if (persist) {
        try {
            localStorage.setItem(THEME_STORAGE_KEY, nextTheme);
        } catch (error) {
            console.warn('保存主题失败:', error);
        }
    }
    updateThemeButton();
    return nextTheme;
}

function toggleTheme() {
    const nextTheme = document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark';
    applyTheme(nextTheme, true);
}

function initTheme() {
    const storedTheme = getStoredTheme();
    const initialTheme = storedTheme || (window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light');
    applyTheme(initialTheme, false);

    if (!storedTheme && window.matchMedia) {
        const media = window.matchMedia('(prefers-color-scheme: dark)');
        const syncSystemTheme = (event) => {
            if (!getStoredTheme()) {
                applyTheme(event.matches ? 'dark' : 'light', false);
            }
        };
        if (typeof media.addEventListener === 'function') {
            media.addEventListener('change', syncSystemTheme);
        } else if (typeof media.addListener === 'function') {
            media.addListener(syncSystemTheme);
        }
    }
}

async function togglePin() {
    const btn = document.getElementById('pin-btn');
    try {
        const response = await fetch('/api/toggle_on_top', {method: 'POST'});
        const result = await response.json();
        if (result.success) {
            isPinned = result.on_top;
            btn.classList.toggle('active', isPinned);
            btn.title = isPinned ? '取消置顶' : '窗口置顶';
        }
    } catch (e) {
        console.error('置顶切换失败:', e);
    }
}

function initWarehouseLayoutSync() {
    if (warehouseLayoutObserver || warehouseLayoutResizeHandler) {
        return;
    }
    syncWarehouseGridLayout();
    warehouseLayoutResizeHandler = () => {
        syncWarehouseGridLayout();
        const panel = document.getElementById('warehouse-panel');
        if (panel && !panel.classList.contains('is-collapsed')) {
            renderWarehouseRegions();
        }
    };
    window.addEventListener('resize', warehouseLayoutResizeHandler);
    if (window.ResizeObserver) {
        const shell = document.getElementById('warehouse-grid-shell');
        if (shell) {
            warehouseLayoutObserver = new ResizeObserver(() => {
                syncWarehouseGridLayout();
                const panel = document.getElementById('warehouse-panel');
                if (panel && !panel.classList.contains('is-collapsed')) {
                    renderWarehouseRegions();
                }
            });
            warehouseLayoutObserver.observe(shell);
        }
    }
}

function initAutoBidUI() {
    setBidStatus('自动出价已切换为坐标点击模式');
}

window.addEventListener('resize', function() {
    Object.keys(draggableButtonStates).forEach((btnId) => repositionDraggableButton(btnId));
});

document.addEventListener('DOMContentLoaded', function() {
    selectedGoldPrices = window.selectedGoldPrices || [];
    selectedRedPrices = window.selectedRedPrices || [];
    const knownGoldCountInput = document.getElementById('known_gold_count');
    if (knownGoldCountInput) {
        knownGoldCountInput.addEventListener('input', () => {
            window.ocrKnownGoldCountFromScreen = false;
        });
    }
    initTheme();
    initCollapsibleSections();
    initWarehouseGrid();
    initWarehouseLayoutSync();
    initCountCombos();
    priceOptionsReady = loadPriceOptions();
    renderSelectedPrices('gold');
    renderSelectedPrices('red');
    setEmptyResults();
    updateLowestBid(null);
    renderCustomBidList();
    updateCustomBidButton();
    syncCustomBidValuesFromServer();
    initAutoBidUI();
    initDraggableButton('pin-btn', togglePin);
    initDraggableButton('theme-btn', toggleTheme);
});
