"""Decide which actions need the user's yes first.

The rules look at what is about to be pressed: the name of the button, the app that gets
Enter, the file that would be deleted. They catch the usual cases, not every case: a page
can give a button a harmless name, and a picture has no name at all.
"""

from __future__ import annotations

import contextvars
import re

RISKY, ALWAYS, NEVER = "risky", "always", "never"
MODES = (RISKY, ALWAYS, NEVER)
#: No answer after this long means no.
ANSWER_SECONDS = 40
_MAX_NAME = 80

PAY, SEND, DELETE, COMMAND, SAFE = "pay", "send", "delete", "command", "safe"
#: What the model has to call each of its steps.
RISKS = (SAFE, PAY, SEND, DELETE, COMMAND)
EFFECTS = {
    PAY: "This may spend money or place an order.",
    SEND: "This may send, post or share something.",
    DELETE: "This may delete something for good.",
    COMMAND: "This may run a command or a program.",
}
# Words for whole-word matching, in the common languages, and in
# Bengali and Hindi. More specific phrases aren't needed: "pay" also finds "Pay now".
_WORDS = {
    PAY: (
        "pay buy purchase checkout order subscribe donate transfer withdraw|place order|"
        "bezahlen kaufen bestellen überweisen abonnieren|zahlungspflichtig bestellen|"
        "pagar comprar pedir transferir suscribirse assinar|"
        "payer acheter commander virer s'abonner|"
        "оплатить купить заказать перевести подписаться|"
        "পেমেন্ট পরিশোধ কিনুন অর্ডার|भुगतान खरीदें ऑर्डर"
    ),
    SEND: (
        "send publish post tweet reply share submit broadcast|go live|"
        "senden absenden veröffentlichen posten teilen antworten|"
        "enviar publicar compartir compartilhar responder postar|"
        "envoyer publier partager répondre soumettre|"
        "отправить опубликовать поделиться ответить|"
        "পাঠান পাঠাও প্রকাশ পোস্ট শেয়ার সাবমিট|জমা দিন|भेजें प्रकाशित पोस्ट साझा सबमिट"
    ),
    DELETE: (
        "delete remove erase uninstall discard wipe unpublish|empty recycle bin|empty trash|"
        "factory reset|löschen entfernen deinstallieren verwerfen|"
        "eliminar borrar quitar desinstalar descartar excluir apagar remover|"
        "supprimer effacer désinstaller|"
        "удалить стереть очистить|"
        "মুছুন ডিলিট|মুছে ফেলুন|हटाएं हटाएँ मिटाएं डिलीट"
    ),
}
# Chinese, Japanese and Korean put no spaces between words.
_PARTS = {
    PAY: "支付 付款 购买 購買 下单 下單 订阅 訂閱 結帳 结账 転账 支払 購入 注文 결제 구매 주문 구독",
    SEND: "发送 傳送 发布 發佈 發布 发表 分享 提交 送信 投稿 公開 共有 보내기 전송 게시 공유 제출",
    DELETE: "删除 刪除 移除 卸载 解除安裝 清空 削除 消去 アンインストール 삭제 제거",
}
_HARMLESS = re.compile(
    r"(?i)^\s*(?:cancel|close|don['’]t|do not|undo|no\b|back\b|view|show|sort|search|filter"
    r"|(?:remove|clear) (?:format|filter|highlight))"
    r"|\b(?:feedback about|order (?:by|history|details|status)|sent)\b"
)
# What a click only opens or selects, whatever it's called: a mail titled "Pay your bill".
_CONTENT = {"listitem", "treeitem", "dataitem", "tabitem", "tab", "edit", "document", "text"}
_LINKS = {"hyperlink", "link"}
_CHAT_APPS = {
    "whatsapp", "whatsapp.root", "telegram", "discord", "slack", "ms-teams", "teams", "signal",
    "messenger", "skype", "outlook", "olk", "thunderbird", "wechat", "weixin", "line", "zoom",
}  # fmt: skip
_BROWSERS = {"chrome", "msedge", "firefox", "brave", "opera", "vivaldi", "comet", "arc"}
_CHAT_PAGES = re.compile(
    r"(?i)\b(?:whatsapp|messenger|telegram|discord|slack|microsoft teams|gmail|outlook|instagram"
    r"|google chat|messages)\b"
)


def _compile(words: str) -> re.Pattern[str]:
    parts = []
    for group in words.split("|"):
        # A group of several phrases is written with one phrase per "|".
        phrases = [group] if group in _PHRASES else group.split()
        parts += [re.escape(phrase) for phrase in phrases]
    # Bengali and Hindi vowel signs are not \w, so \b would end a word too early.
    return re.compile(rf"(?i)(?<![^\W_])(?:{'|'.join(parts)})(?![^\W_]|[\u0900-\u09ff])")


_PHRASES = {
    "place order", "zahlungspflichtig bestellen", "go live", "empty recycle bin", "empty trash",
    "factory reset", "জমা দিন", "মুছে ফেলুন",
}  # fmt: skip
_PATTERNS = {effect: _compile(words) for effect, words in _WORDS.items()}


def effect_of_press(name: str, control_type: str = "") -> str | None:
    """Return what pressing a control with this name may do, or None if it looks harmless."""
    kind = control_type.casefold().replace(" ", "").removesuffix("control")
    words = " ".join(name.split())
    if not words or kind in _CONTENT or len(words) > _MAX_NAME or _HARMLESS.search(words):
        return None
    for effect in (PAY, DELETE, SEND):
        found = _PATTERNS[effect].search(words)
        if found and kind in _LINKS and (found.start() > 0 or len(words.split()) > 4):
            continue  # A headline, not a command.
        if found or any(part in words for part in _PARTS[effect].split()):
            return effect
    return None


def is_chat(process: str, title: str) -> bool:
    """Return whether Enter sends a message in this window."""
    app = process.casefold().removesuffix(".exe")
    return app in _CHAT_APPS or (app in _BROWSERS and bool(_CHAT_PAGES.search(title)))


def effect_of_keys(shortcut: str, process: str, title: str) -> str | None:
    """Return what a key combination may do in the window that gets it."""
    keys = {key.strip() for key in shortcut.casefold().split("+")}
    app = process.casefold().removesuffix(".exe")
    if keys & {"enter", "return"} and is_chat(process, title):
        return SEND
    if app == "explorer" and (
        keys & {"delete", "del"} or keys in ({"ctrl", "d"}, {"control", "d"})
    ):
        return DELETE
    return None


# The name the user has said yes to, for the call that is running. None: nobody was asked.
approved_target: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "winaloftlive_approved_target", default=None
)
# Whether the gate looked at the running call at all. Direct calls of a service don't.
gated: contextvars.ContextVar[bool] = contextvars.ContextVar(
    "winaloftlive_approval_gated", default=False
)


def _plain(name: str) -> str:
    return " ".join(name.split()).casefold()


def changed_since(name: str, control_type: str) -> bool:
    """Return whether a press would now do something that the user was not asked about."""
    approved = approved_target.get()
    if not gated.get() or (approved is not None and _plain(approved) == _plain(name)):
        return False
    return effect_of_press(name, control_type) is not None


def visible(text: str) -> str:
    """Show characters that could hide what a text really does."""
    return "".join(
        char if char in "\n\t" or char.isprintable() else f"<U+{ord(char):04X}>" for char in text
    )
