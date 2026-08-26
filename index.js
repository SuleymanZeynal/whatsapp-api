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

    // client.getProfilePicUrl() istifade etmirik, cunki puppeteer sehife-daxili
    // xetani Node-a kocurende cox melumat itirir (yalniz qisa mesaj qalir).
    // Xetani birbasa sehife kontekstinde tutub tam formada geri qaytaririq ki,
    // esl sebebi gore bilek.
    const result = await client.pupPage.evaluate(async (contactId) => {
      try {
        // window.WWebJS.getChat() cagirir findOrCreateLatestChat-i, o da
        // bu nomre ile hec bir "chat" movcud olmayanda (mesajlasma tarixce
        // yoxdursa) IndexedDB-de "No key or key range specified" xetasi
        // ile cokur. Contact kolleksiyasindan birbasa cekmek bu problemi
        // baypas edir, cunki chat yaradilmasina ehtiyac qalmir.
        const contactWid = window.require('WAWebWidFactory').createWid(contactId);
        const contact = await window
          .require('WAWebCollections')
          .Contact.find(contactWid);
        const contactModel = window.WWebJS.getContactModel(contact);

        const profilePic = await window
          .require('WAWebContactProfilePicThumbBridge')
          .requestProfilePicFromServer(contact);

        const aboutRes = await window
          .require('WAWebContactStatusBridge')
          .getStatus({ token: '', wid: contactWid });

        return {
          ok: true,
          url: profilePic ? profilePic.eurl : null,
          pushname: contactModel.pushname || null,
          savedName: contactModel.name || null,
          shortName: contactModel.shortName || null,
          about: typeof aboutRes.status === 'string' ? aboutRes.status : null,
        };
      } catch (err) {
        return {
          ok: false,
          name: err && err.name,
          message: err && err.message,
          stack: err && err.stack,
        };
      }
    }, chatId);

    if (!result.ok) {
      console.error('Avatar evaluate xetasi:', result);
      return res.status(502).json({ error: 'Avatar sehife kontekstinde alina bilmedi.', debug: result });
    }

    res.json({
      number,
      avatarUrl: result.url,
      pushname: result.pushname,
      savedName: result.savedName,
      shortName: result.shortName,
      about: result.about,
    });
  } catch (err) {
    console.error(err);
    res.status(500).json({ error: 'Avatar elde edilerken xeta bas verdi.' });
  }
});

app.listen(PORT, () => {
  console.log(`Server ${PORT} portunda isleyir.`);
});
