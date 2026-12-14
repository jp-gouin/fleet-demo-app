(function () {
  var cart = [];
  var app = document.getElementById('app');
  app.innerHTML =
    '<header><span class="logo">&#9749;</span><h1>Chameleon Coffee</h1>' +
    '<p>Small-batch roasts, shipped fresh.</p></header>' +
    '<div id="cartbar" class="cartbar"><span id="cartcount">Cart is empty</span>' +
    '<button id="checkout" disabled>Checkout</button></div>' +
    '<main><div id="status" class="status">Loading catalog&hellip;</div>' +
    '<section id="products" class="grid"></section></main>' +
    '<footer>storefront v2.4.1 &middot; served by Kubernetes</footer>';

  function post(url, body) {
    return fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' },
                        body: JSON.stringify(body) })
      .then(function (r) { return r.json().then(function (j) { j._status = r.status; return j; }); });
  }

  function refreshCart(msg) {
    var n = cart.reduce(function (s, i) { return s + i.qty; }, 0);
    document.getElementById('cartcount').textContent = msg || (n ? n + ' item(s) in cart' : 'Cart is empty');
    document.getElementById('checkout').disabled = n === 0;
  }

  function add(id) {
    post('/api/cart', { id: id, qty: 1 }).then(function (r) {
      if (r._status !== 200) { return refreshCart('Could not add item: ' + r.error); }
      var line = cart.filter(function (i) { return i.id === id; })[0];
      if (line) { line.qty += 1; } else { cart.push({ id: id, qty: 1 }); }
      refreshCart();
    });
  }

  document.getElementById('checkout').onclick = function () {
    refreshCart('Processing payment…');
    post('/api/checkout', { items: cart }).then(function (r) {
      if (r._status === 200) {
        cart = [];
        refreshCart('Order ' + r.order + ' confirmed — $' + r.total.toFixed(2) + '. Thank you!');
      } else {
        refreshCart('Checkout failed: ' + r.error + '. Please try again.');
      }
    });
  };

  fetch('/api/products')
    .then(function (r) {
      if (!r.ok) { throw new Error('catalog-api returned HTTP ' + r.status); }
      return r.json();
    })
    .then(function (data) {
      document.getElementById('status').remove();
      var grid = document.getElementById('products');
      grid.innerHTML = data.products.map(function (p) {
        return '<article class="card"><div class="swatch" style="background:' + p.color + '"></div>' +
          '<h2>' + p.name + '</h2><p>' + p.notes + '</p>' +
          '<div class="price">$' + p.price.toFixed(2) + '</div>' +
          '<button data-id="' + p.id + '">Add to cart</button></article>';
      }).join('');
      grid.onclick = function (e) { if (e.target.dataset.id) { add(e.target.dataset.id); } };
    })
    .catch(function (e) {
      var s = document.getElementById('status');
      s.className = 'status error';
      s.textContent = 'Catalog unavailable: ' + e.message;
    });
})();
