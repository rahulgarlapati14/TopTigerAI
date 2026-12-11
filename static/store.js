const money = new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD', maximumFractionDigits: 2 });
const price = cents => money.format(cents / 100);
const find = id => document.getElementById(id);

export function bindStore(request) {
  const deck = find('store-passes');
  const status = find('store-status');
  const payment = find('store-checkout');
  let catalog;
  let checkout;
  let stripeScript;
  let loading;
  let revision = 0;
  const attempts = new Map();

  function closeCheckout() {
    revision += 1;
    checkout?.destroy();
    checkout = undefined;
    payment.hidden = true;
    deck.hidden = false;
  }

  async function refreshOrders() {
    const orders = await request('store/orders');
    find('store-order-panel').hidden = !orders.length;
    find('store-orders').replaceChildren(...orders.map(order => {
      const row = document.createElement('li');
      const title = document.createElement('strong');
      title.textContent = order.items.map(item => item.name).join(', ');
      const description = document.createElement('p');
      const label = { paid: 'Paid', pending: 'Awaiting payment', expired: 'Expired' }[order.status];
      description.textContent = price(order.total) + ' · ' + label;
      row.append(title, description);
      return row;
    }));
    return orders;
  }

  async function paymentComplete(orderId) {
    closeCheckout();
    status.textContent = 'Confirming payment…';
    try {
      for (let count = 0; count < 4; count += 1) {
        const orders = await refreshOrders();
        if (orders.some(order => order.id === orderId && order.status === 'paid')) {
          status.textContent = 'Payment confirmed. Your purchase is listed below.';
          for (const [id, attempt] of attempts) {
            if (attempt === orderId) attempts.delete(id);
          }
          return;
        }
        if (count < 3) await new Promise(resolve => setTimeout(resolve, 1500));
      }
    } catch { /* Keep the order available to check again. */ }
    status.textContent = 'Payment confirmation is pending. Check your purchases again shortly.';
  }

  function loadStripe() {
    stripeScript ??= new Promise((resolve, reject) => {
      const script = document.createElement('script');
      script.src = 'https://js.stripe.com/v3/';
      script.onload = resolve;
      script.onerror = () => {
        script.remove();
        stripeScript = undefined;
        reject(new Error('Couldn’t load the payment form.'));
      };
      document.head.append(script);
    });
    return stripeScript;
  }

  async function openCheckout(product, button) {
    const requestRevision = ++revision;
    button.disabled = true;
    status.textContent = 'Opening checkout…';
    try {
      if (!attempts.has(product.id)) attempts.set(product.id, crypto.randomUUID());
      await loadStripe();
      if (requestRevision !== revision) return;
      const result = await request('store/checkout', 'POST', {
        attempt: attempts.get(product.id), items: [{ id: product.id, quantity: 1 }],
      });
      if (requestRevision !== revision) return;
      const embedded = await window.Stripe(result.publishable_key).initEmbeddedCheckout({
        clientSecret: result.client_secret,
        onComplete: () => paymentComplete(result.order_id),
      });
      if (requestRevision !== revision) {
        embedded.destroy();
        return;
      }
      checkout = embedded;
      payment.hidden = false;
      deck.hidden = true;
      checkout.mount('#stripe-checkout');
      status.textContent = '';
      find('store-checkout-title').focus();
    } catch (error) {
      if (requestRevision !== revision) return;
      if (error.status === 409) attempts.delete(product.id);
      closeCheckout();
      status.textContent = error.message;
    } finally {
      button.disabled = false;
    }
  }

  function renderPasses() {
    deck.replaceChildren(...catalog.products.map((product, index) => {
      const card = document.createElement('details');
      card.className = 'pass-card';
      const front = document.createElement('summary');
      const brand = document.createElement('img');
      brand.src = '/static/top-tiger-logo.png';
      brand.alt = '';
      brand.width = 54;
      brand.height = 36;
      const name = document.createElement('strong');
      name.textContent = product.name;
      const amount = document.createElement('span');
      amount.textContent = price(product.cents) + (product.billing === 'monthly' ? ' / month' : '');
      const detail = document.createElement('div');
      detail.className = 'pass-detail';
      const description = document.createElement('p');
      description.textContent = product.description;
      detail.append(description);
      if (catalog.checkout) {
        const button = document.createElement('button');
        button.type = 'button';
        button.className = 'primary';
        button.textContent = 'Continue to checkout';
        button.addEventListener('click', () => openCheckout(product, button));
        detail.append(button);
      }
      front.append(brand, name, amount);
      card.dataset.finish = ['copper', 'amber', 'ivory'][index % 3];
      card.append(front, detail);
      card.addEventListener('toggle', () => {
        if (!card.open) return;
        for (const sibling of deck.children) if (sibling !== card) sibling.open = false;
      });
      return card;
    }));
  }

  find('store-close-checkout').addEventListener('click', () => {
    closeCheckout();
    find('store-title').focus();
  });
  find('store-refresh-orders').addEventListener('click', () => refreshOrders().catch(() => {
    status.textContent = 'Couldn’t refresh your purchases.';
  }));

  return {
    open() {
      loading ??= request('store/catalog').then(result => {
        catalog = result;
        renderPasses();
        const order = new URLSearchParams(location.search).get('order');
        if (order) paymentComplete(order);
        else {
          status.textContent = catalog.checkout ? (catalog.test ? 'Test checkout' : '') : 'Pass preview · Checkout coming soon';
          refreshOrders().catch(() => {});
        }
      }).catch(() => {
        loading = undefined;
        status.textContent = 'Couldn’t load gym passes. Open Store again to retry.';
      });
    },
    close: closeCheckout,
  };
}
