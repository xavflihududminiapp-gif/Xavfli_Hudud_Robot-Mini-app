/* Xavfli Hudud — bot qoidalari va maxfiylik siyosati matnlari */
(function () {
  const S = a => a.map(([t, l], i) => `<section class="doc-sec"><h3><i>${i + 1}</i>${t}</h3><ul>${l.map(x => `<li>${x}</li>`).join('')}</ul></section>`).join('');
  window.XH_DOCS = {
    rules: { title: 'Bot qoidalari', html:
      '<p class="doc-lead">Xavfli Hudud botidan foydalanishdan oldin quyidagi qoidalar bilan tanishib chiqing.</p>' + S([
      ['Yosh cheklovi', ['18 yoshga to‘lmagan shaxslarning botdan foydalanishi qat’iyan taqiqlanadi.', 'Faqat 18 yoshga to‘lgan foydalanuvchilarga ruxsat beriladi.']],
      ['Media materiallarini tarqatish', ['Botdagi barcha video, rasm va boshqa materiallar faqat shaxsiy foydalanish uchun mo‘ljallangan.', 'Ularni uchinchi shaxslarga yuborish, boshqa kanal yoki guruhlarga joylashtirish va internetda tarqatish taqiqlanadi.', 'Video havolasini faqat 18 yoshga to‘lgan tanishlaringizga, shaxsiy xabar orqali yuborishingiz mumkin.']],
      ['Referral qoidalari', ['Referral havolasini ommaviy kanal va guruhlarda tarqatish taqiqlanadi. Uni faqat shaxsiy xabar orqali do‘stlaringizga yuboring.', 'Soxta akkaunt ochib yoki yolg‘on ma’lumot bilan taklif qilib referral yig‘ish mumkin emas.', 'Har bir haqiqiy taklif qilingan foydalanuvchi uchun belgilangan miqdorda bonus beriladi.', 'Referral tizimidan suiiste’mol qilganlarning hisoblari bloklanishi mumkin.']],
      ['Foydalanish tartibi', ['Bot imkoniyatlaridan foydalanishda belgilangan tartibga rioya qiling.', 'To‘lov, VIP obuna va xaridlarda botdagi ko‘rsatmalarga amal qiling.', 'Texnik muammo yoki savol bo‘lsa, Yordam bo‘limi orqali administratorga murojaat qiling.']],
      ['Qoidabuzarlik uchun javobgarlik', ['Qoidalarni buzgan foydalanuvchilarga cheklovlar qo‘llanilishi mumkin.', 'Jiddiy qoidabuzarlikda foydalanuvchi botdan butunlay chetlashtiriladi.', 'Cheklovlar bo‘yicha administrator qarori asosiy hisoblanadi.']]
    ]) + '<p class="doc-note"><b>Diqqat!</b> Botdan foydalanishni davom ettirish orqali siz yuqoridagi qoidalar bilan tanishganingizni va ularga rioya qilishga roziligingizni bildirasiz.</p>' },
    privacy: { title: 'Maxfiylik siyosati', html:
      '<p class="doc-lead">Xavfli Hudud sizning ma’lumotlaringizni qanday yig‘ishi, ishlatishi va himoya qilishini shu yerda ochiq tushuntiramiz.<br><small>Yangilangan: 2026-yil, dekabr</small></p>' + S([
      ['Qanday ma’lumotlar yig‘iladi', ['Telegram ID raqamingiz, ismingiz va username’ingiz (ularni Telegram taqdim etadi).', 'Balans, VIP muddati, referral hamda to‘lovlar tarixi.', 'Hisobni to‘ldirishda yuborgan to‘lov cheki (rasm).', 'Ko‘rgan, saqlagan va baholagan videolaringiz.', 'Biz telefon raqamingizni, joylashuvingizni yoki parollaringizni so‘ramaymiz.']],
      ['Ma’lumotlar nima uchun kerak', ['Hisobingizni yuritish va to‘lovlarni tekshirish uchun.', 'VIP obuna va referral bonuslarni to‘g‘ri hisoblash uchun.', 'Saqlanganlar va baholaringizni eslab qolish uchun.', 'Suiiste’molning oldini olish va xizmat sifatini yaxshilash uchun.']],
      ['Uchinchi shaxslar bilan bo‘lishish', ['Ma’lumotlaringiz sotilmaydi va reklama maqsadida berilmaydi.', 'Faqat qonun talab qilgan holatlardagina ochilishi mumkin.', 'Xizmat Telegram platformasi orqali ishlaydi; dizayn shriftlari Google Fonts xizmatidan yuklanadi.']],
      ['Saqlash va xavfsizlik', ['Ma’lumotlarga faqat vakolatli administratorlar kira oladi.', 'Himoya uchun oqilona choralar ko‘riladi, biroq internetda mutlaq xavfsizlikni kafolatlab bo‘lmaydi.']],
      ['Yosh cheklovi', ['Xizmat faqat 18 yoshdan oshganlar uchun.', 'Voyaga yetmaganlardan ongli ravishda ma’lumot yig‘ilmaydi; bunday hisob aniqlansa, u o‘chiriladi.']],
      ['Sizning huquqlaringiz', ['Hisobingiz va ma’lumotlaringiz o‘chirilishini so‘rashingiz mumkin.', 'Noto‘g‘ri ma’lumotni tuzatishni so‘rashingiz mumkin.', 'Buning uchun Yordam bo‘limi orqali administratorga murojaat qiling.']],
      ['Siyosatdagi o‘zgarishlar', ['Siyosat vaqti-vaqti bilan yangilanishi mumkin. Yangi versiya shu yerda e’lon qilinadi.', 'Yangilanishdan keyin ilovadan foydalanishni davom ettirsangiz, yangi shartlarga rozilik bildirgan hisoblanasiz.']]
    ]) }
  };
})();
