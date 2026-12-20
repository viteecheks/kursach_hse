// Не показываем сохранённый снимок кабинета при возврате из bfcache.
window.addEventListener("pagehide", event => {
    if (event.persisted) document.body.hidden = true;
});
window.addEventListener("pageshow", event => {
    if (event.persisted) window.location.reload();
});
