(function () {
  try {
    var t = localStorage.getItem('poshtik-theme') || 'dark';
    if (t !== 'light' && t !== 'dark') t = 'dark';
    document.documentElement.setAttribute('data-theme', t);
  } catch (e) { }
})();
