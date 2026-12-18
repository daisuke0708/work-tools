const express = require('express');
const bodyParser = require('body-parser');
const fs = require('fs');
const path = require('path');

const app = express();
const PORT = process.env.PORT || 3000;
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

// 全データ取得（GASからもEC依頼を同期）
app.get('/api/data', async (req, res) => {
    const data = loadData();
    try {
        const response = await fetch(GAS_URL);
        const sheetRequests = await response.json();
        if (Array.isArray(sheetRequests)) {
            sheetRequests.forEach(sr => {
                const existing = data.ecRequests.find(loc => String(loc.id) === String(sr.id));
                if (existing && existing.status === '取り消し') {
                    sr.status = '取り消し';
                }
            });
            data.ecRequests = sheetRequests;
        }
    } catch (err) {
        console.error('GASデータ取得エラー:', err);
    }
    res.json(data);
});

// EC依頼の新規送信（メモリ・SSD対応）
app.post('/api/ec-requests', async (req, res) => {
    const payload = {
        id: Date.now(),
        ...req.body
    };
    try {
        await fetch(GAS_URL, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload)
        });
        
        const data = loadData();
        if (!data.ecRequests) data.ecRequests = [];
        data.ecRequests.push({ ...payload, status: '未対応', date: new Date().toLocaleString('ja-JP') });
        saveData(data);

        res.json({ success: true, data });
    } catch (err) {
        console.error('GAS送信エラー:', err);
        res.json({ success: false, message: 'スプレッドシートへの送信に失敗しました。' });
    }
});

// 依頼取り消し
app.post('/api/ec-requests/cancel/:id', (req, res) => {
    const data = loadData();
    const targetId = String(req.params.id);
    const reqItem = data.ecRequests.find(r => String(r.id) === targetId);
    if (!reqItem) return res.json({ success: false, message: '依頼が見つかりません。' });

    reqItem.status = '取り消し';
    saveData(data);
    res.json({ success: true, data });
});

app.listen(PORT, () => {
    console.log(`First Factory Server running on http://localhost:${PORT}`);
});