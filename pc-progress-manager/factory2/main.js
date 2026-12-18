const { app, BrowserWindow } = require('electron');
const path = require('path');

// サーバー（server.js）をアプリの中で一緒に起動する
require('./server.js');

function createWindow() {
    const mainWindow = new BrowserWindow({
        width: 1000,
        height: 800,
        webPreferences: {
            nodeIntegration: false
        }
    });

    // 自分で立ち上げたローカルサーバーの画面を表示する
    mainWindow.loadURL('http://localhost:3000');
}

app.whenReady().then(() => {
    createWindow();

    app.on('activate', () => {
        if (BrowserWindow.getAllWindows().length === 0) {
            createWindow();
        }
    });
});

app.on('window-all-closed', () => {
    if (process.platform !== 'darwin') {
        app.on('window-all-closed', () => {
            app.quit();
        });
    }
});