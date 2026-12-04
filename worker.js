// Cloudflare Worker: отвечает на кнопку «Ещё новость».
// Переменные: BOT_TOKEN, CHAT_ID, WEBHOOK_SECRET, NEWS_URL
export default {
  async fetch(request, env) {
    if (request.headers.get("X-Telegram-Bot-Api-Secret-Token") !== env.WEBHOOK_SECRET) {
      return new Response("forbidden", { status: 403 });
    }
    const query = (await request.json()).callback_query;
    if (!query || String(query.message?.chat.id) !== env.CHAT_ID) return new Response("ok");

    const api = (method, body) =>
      fetch(`https://api.telegram.org/bot${env.BOT_TOKEN}/${method}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });

    const [day, index] = query.data.split(":");
    const n = Number(index);
    const response = await fetch(env.NEWS_URL);
    const data = response.ok ? await response.json() : null;

    if (!data || data.day !== day || !data.news[n]) {
      await api("answerCallbackQuery", { callback_query_id: query.id, text: "Эта подборка уже недоступна" });
      return new Response("ok");
    }

    await api("answerCallbackQuery", { callback_query_id: query.id });
    // Убираем кнопку со старого сообщения, чтобы не было повторов
    await api("editMessageReplyMarkup", { chat_id: env.CHAT_ID, message_id: query.message.message_id });
    const message = {
      chat_id: env.CHAT_ID,
      text: data.news[n].slice(0, 4000),
      parse_mode: "HTML",
      disable_web_page_preview: true,
    };
    if (data.news[n + 1]) {
      message.reply_markup = { inline_keyboard: [[{ text: "Ещё новость", callback_data: `${day}:${n + 1}` }]] };
    }
    await api("sendMessage", message);
    return new Response("ok");
  },
};
