const express = require('express');
const qrcode = require('qrcode-terminal');
const { Client, LocalAuth } = require('whatsapp-web.js');

const PORT = process.env.PORT || 3000;

const client = new Client({
  authStrategy: new LocalAuth(),
  puppeteer: {
    headless: true,
    executablePath: process.env.CHROMIUM_PATH || undefined,
    args: ['--no-sandbox', '--disable-setuid-sandbox'],
  },
});

let isReady = false;

client.on('qr', (qr) => {
  console.log('WhatsApp hesabinizi qosmaq ucun bu QR kodu WhatsApp > Linked Devices ile skan edin:');
  qrcode.generate(qr, { small: true });
});

client.on('ready', () => {
  isReady = true;
  console.log('WhatsApp client hazirdir.');
});

client.on('auth_failure', (msg) => {
  console.error('Autentifikasiya alinmadi:', msg);
});

client.on('disconnected', (reason) => {
  isReady = false;
  console.error('WhatsApp baglantisi kesildi:', reason);
});

client.initialize().catch((err) => {
  console.error('WhatsApp client-i ise salmaq alinmadi:', err);
});

const app = express();

app.get('/avatar/:number', async (req, res) => {
  if (!isReady) {
    return res.status(503).json({ error: 'WhatsApp client hele hazir deyil. QR kodu skan edib gozleyin.' });
  }

  const number = req.params.number.replace(/\D/g, '');
  if (!number) {
    return res.status(400).json({ error: 'Duzgun nomre daxil edin (mes: 994501234567).' });
  }

  const chatId = `${number}@c.us`;

  try {
    const isRegistered = await client.isRegisteredUser(chatId);
    if (!isRegistered) {
      return res.status(404).json({ error: 'Bu nomre WhatsApp-da qeydiyyatdan kecmeyib.' });
    }

    let avatarUrl;
    try {
      avatarUrl = await client.getProfilePicUrl(chatId);
    } catch (picErr) {
      // whatsapp-web.js'in mexfilik xetasini (ServerStatusCodeError) tanimasi
      // WhatsApp Web-in daxili kodu deyisdikce qirila bilir; bu vezyette
      // ele adeten istifadecinin avatarini gizletmesi anlamina gelir.
      console.error('getProfilePicUrl xetasi (avatar mexfi ola biler):', picErr);
      return res.status(404).json({ error: 'Bu istifadecinin avatari yoxdur ve ya mexfilik ayarlari ile gizledilib.' });
    }

    if (!avatarUrl) {
      return res.status(404).json({ error: 'Bu istifadecinin avatari yoxdur ve ya mexfilik ayarlari ile gizledilib.' });
    }

    res.json({ number, avatarUrl });
  } catch (err) {
    console.error(err);
    res.status(500).json({ error: 'Avatar elde edilerken xeta bas verdi.' });
  }
});

app.listen(PORT, () => {
  console.log(`Server ${PORT} portunda isleyir.`);
});
