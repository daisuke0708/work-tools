const express = require('express');
const bodyParser = require('body-parser');
const fs = require('fs');
const path = require('path');

const app = express();
const PORT = process.env.PORT || 3001;
const DATA_FILE = path.join(__dirname, 'data.json');

const GAS_URL = 'https://script.google.com/macros/s/【ここにGASのデプロイURL】/exec';

app.use(bodyParser.json());
app.use(express.static(path.join(__dirname, 'public')));

const defaultData = {
    projects: [],
    ecRequests: [],
    directInventory: [],
    ecInventory: [],
    shortages: [],
    defects: []
};

function loadData() {
    if (!fs.existsSync(DATA_FILE)) {
        fs.writeFileSync(DATA_FILE, JSON.stringify(defaultData, null, 2), 'utf8');
    }
    try {
        const raw = fs.readFileSync(DATA_FILE, 'utf8');
        const data = JSON.parse(raw);
        return { ...defaultData, ...data };
    } catch (e) {
        return defaultData;
    }
}

function saveData(data) {
    fs.writeFileSync(DATA_FILE, JSON.stringify(data, null, 2), 'utf8');
}

// データ取得とGASからの同期（ローカルのステータスを確実に保持）
app.get('/api/data', async (req, res) => {
    const data = loadData();
    try {
        const response = await fetch(GAS_URL);
        const text = await response.text();
        
        // 万が一HTMLが返ってきた場合の安全ガード
        if (text.trim().startsWith('<')) {
            console.error('GASからHTMLが返されました。デプロイのアクセス権限を確認してください。');
        } else {
            const sheetRequests = JSON.parse(text);
            if (Array.isArray(sheetRequests)) {
                // スプレッドシートのデータを取り込みつつ、ローカル側の「完了」や「取り消し」ステータスを保護
                sheetRequests.forEach(sr => {
                    const existing = data.ecRequests.find(loc => String(loc.id) === String(sr.id));
                    if (existing) {
                        sr.status = existing.status; // ローカルの状態を優先維持
                    }
                });
                data.ecRequests = sheetRequests;
                saveData(data);
            }
        }
    } catch (err) {
        console.error('GASデータ取得エラー:', err);
    }
    res.json(data);
});

// 案件登録
app.post('/api/projects', (req, res) => {
    const data = loadData();
    const { sourceType, shortageItem, shortageCount, shortageNote, ...projData } = req.body;
    const targetCount = Number(projData.targetCount) || 1;

    if (sourceType === 'direct') {
        let inv = data.directInventory.find(i => 
            i.category === projData.category && i.maker === projData.maker && 
            i.model === projData.model && i.cpu === projData.cpu
        );
        if (inv) {
            inv.stock -= targetCount;
        } else {
            data.directInventory.push({
                id: Date.now(),
                category: projData.category,
                maker: projData.maker,
                model: projData.model,
                cpu: projData.cpu,
                memory: '-', ssd: '-', camera: '-', tenkey: '-', wifi: '-', resolution: '-',
                stock: -targetCount
            });
        }
    } else if (sourceType === 'ec') {
        let inv = data.ecInventory.find(i => 
            i.month === projData.month && i.category === projData.category && 
            i.maker === projData.maker && i.model === projData.model && i.cpu === projData.cpu &&
            i.memory === projData.memory && i.ssd === projData.ssd
        );
        if (inv) {
            inv.stock -= targetCount;
        } else {
            data.ecInventory.push({
                id: Date.now(),
                month: projData.month,
                category: projData.category,
                maker: projData.maker,
                model: projData.model,
                cpu: projData.cpu,
                memory: projData.memory || '-',
                ssd: projData.ssd || '-',
                stock: -targetCount
            });
        }
    }

    const newProj = { id: Date.now(), ...projData, targetCount, status: '未対応' };
    data.projects.push(newProj);

    if (shortageItem && shortageItem.trim() !== '') {
        data.shortages.push({
            id: Date.now(),
            projectName: projData.projectName,
            item: shortageItem,
            count: Number(shortageCount) || 1,
            note: shortageNote || ''
        });
    }

    saveData(data);
    res.json({ success: true, data });
});

app.put('/api/projects/:id', (req, res) => {
    const data = loadData();
    const targetId = String(req.params.id);
    const proj = data.projects.find(p => String(p.id) === targetId);
    if (!proj) return res.json({ success: false, message: '案件が見つかりません。' });

    if (req.body.status !== undefined) proj.status = req.body.status;
    if (req.body.targetCount !== undefined) proj.targetCount = Number(req.body.targetCount);

    saveData(data);
    res.json({ success: true, data });
});

// EC依頼ステータス変更（ID完全一致チェック & 在庫なし時はマイナス登録）
app.post('/api/ec-requests/status/:id', (req, res) => {
    const data = loadData();
    const targetId = String(req.params.id);
    const reqItem = data.ecRequests.find(r => String(r.id) === targetId);
    if (!reqItem) return res.json({ success: false, message: '依頼データが見つかりません。' });

    const newStatus = req.body.status;
    
    if (reqItem.status === '未対応' && newStatus === '完了') {
        let inv = data.ecInventory.find(i => 
            i.month === reqItem.month && i.category === reqItem.category && 
            i.maker === reqItem.maker && i.model === reqItem.model && i.cpu === reqItem.cpu &&
            i.memory === reqItem.memory && i.ssd === reqItem.ssd
        );
        if (inv) {
            inv.stock -= Number(reqItem.count) || 1;
        } else {
            // 在庫がない場合はメーカー、型番、CPU等の情報とマイナス台数で新規登録
            data.ecInventory.push({
                id: Date.now(),
                month: reqItem.month,
                category: reqItem.category,
                maker: reqItem.maker,
                model: reqItem.model,
                cpu: reqItem.cpu,
                memory: reqItem.memory || '-',
                ssd: reqItem.ssd || '-',
                stock: -(Number(reqItem.count) || 1)
            });
        }
    } else if (reqItem.status === '完了' && newStatus === '未対応') {
        let inv = data.ecInventory.find(i => 
            i.month === reqItem.month && i.category === reqItem.category && 
            i.maker === reqItem.maker && i.model === reqItem.model && i.cpu === reqItem.cpu &&
            i.memory === reqItem.memory && i.ssd === reqItem.ssd
        );
        if (inv) inv.stock += Number(reqItem.count) || 1;
    }

    reqItem.status = newStatus;
    saveData(data);
    res.json({ success: true, data });
});

app.post('/api/direct-inventory', (req, res) => {
    const data = loadData();
    const { category, maker, model, cpu, memory, ssd, camera, tenkey, wifi, resolution, count, actionSource } = req.body;
    const numCount = Number(count);

    let existing = data.directInventory.find(i => 
        i.category === category && i.maker === maker && i.model === model && i.cpu === cpu &&
        i.memory === memory && i.ssd === ssd && i.camera === camera && i.tenkey === tenkey && i.wifi === wifi && i.resolution === resolution
    );

    if (existing) {
        if (actionSource === 'add') existing.stock += numCount;
        else existing.stock -= numCount;
    } else if (actionSource === 'add') {
        data.directInventory.push({
            id: Date.now(),
            category, maker, model, cpu, memory, ssd, camera, tenkey, wifi, resolution,
            stock: numCount
        });
    }

    saveData(data);
    res.json({ success: true, data });
});

app.post('/api/ec-inventory', (req, res) => {
    const data = loadData();
    const { month, category, maker, model, cpu, memory, ssd, count, actionSource } = req.body;
    const numCount = Number(count);

    let existing = data.ecInventory.find(i => 
        i.month === month && i.category === category && i.maker === maker && i.model === model && i.cpu === cpu &&
        i.memory === memory && i.ssd === ssd
    );

    if (existing) {
        if (actionSource === 'add') existing.stock += numCount;
        else existing.stock -= numCount;
    } else if (actionSource === 'add') {
        data.ecInventory.push({
            id: Date.now(),
            month, category, maker, model, cpu, memory: memory || '-', ssd: ssd || '-',
            stock: numCount
        });
    }

    saveData(data);
    res.json({ success: true, data });
});

app.post('/api/disposal', (req, res) => {
    const data = loadData();
    const { inventoryType, itemId, count, reason } = req.body;
    const targetList = inventoryType === 'direct' ? data.directInventory : data.ecInventory;
    const targetId = String(itemId);
    const item = targetList.find(i => String(i.id) === targetId);

    if (!item) {
        return res.json({ success: false, message: 'アイテムが見つかりません。' });
    }

    item.stock -= Number(count);

    data.defects.push({
        id: Date.now(),
        type: inventoryType === 'direct' ? '直販在庫除外' : 'EC在庫除外',
        item: `${item.maker || ''} / ${item.model} / ${item.cpu}`,
        count: Number(count),
        reason: reason || '故障・使用不可',
        date: new Date().toLocaleString('ja-JP')
    });

    saveData(data);
    res.json({ success: true, data });
});

app.delete('/api/inventory/:type/:id', (req, res) => {
    const data = loadData();
    const { type, id } = req.params;
    const targetId = String(id);
    if (type === 'direct') {
        data.directInventory = data.directInventory.filter(i => String(i.id) !== targetId);
    } else if (type === 'ec') {
        data.ecInventory = data.ecInventory.filter(i => String(i.id) !== targetId);
    }
    saveData(data);
    res.json({ success: true, data });
});

app.delete('/api/projects/:id', (req, res) => {
    const data = loadData();
    const targetId = String(req.params.id);
    data.projects = data.projects.filter(p => String(p.id) !== targetId);
    saveData(data);
    res.json({ success: true, data });
});

app.delete('/api/ec-requests/:id', (req, res) => {
    const data = loadData();
    const targetId = String(req.params.id);
    data.ecRequests = data.ecRequests.filter(r => String(r.id) !== targetId);
    saveData(data);
    res.json({ success: true, data });
});

app.delete('/api/shortages/:id', (req, res) => {
    const data = loadData();
    const targetId = String(req.params.id);
    data.shortages = data.shortages.filter(s => String(s.id) !== targetId);
    saveData(data);
    res.json({ success: true, data });
});

app.delete('/api/defects/:id', (req, res) => {
    const data = loadData();
    const targetId = String(req.params.id);
    data.defects = data.defects.filter(d => String(d.id) !== targetId);
    saveData(data);
    res.json({ success: true, data });
});

app.listen(PORT, () => {
    console.log(`Second Factory Server running on http://localhost:${PORT}`);
});