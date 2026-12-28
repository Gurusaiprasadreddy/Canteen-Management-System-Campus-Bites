// Cart utility functions

export const getCart = () => {
  const cart = localStorage.getItem('cart');
  return cart ? JSON.parse(cart) : [];
};

// An order goes to one canteen, so a cart can only hold items from one
export const isFromAnotherCanteen = (item) =>
  getCart().some((cartItem) => cartItem.canteen_id !== item.canteen_id);

// Adds the item. If the cart belongs to another canteen, asks before replacing it.
export const addToCartWithConfirm = (item) => {
  if (isFromAnotherCanteen(item)) {
    if (!window.confirm('Your cart has items from another canteen. Clear it and add this item instead?')) {
      return false;
    }
    clearCart();
  }
  addToCart(item, 1);
  return true;
};

// Updates prices from the current menu and drops items that can't be ordered.
// Returns the names of dropped items and whether any price changed.
export const syncCartWithMenu = (menuItems) => {
  const menu = new Map(menuItems.map((item) => [item.item_id, item]));
  const removed = [];
  let priceChanged = false;

  const cart = getCart().flatMap((cartItem) => {
    const current = menu.get(cartItem.item_id);
    if (!current || !current.available || current.stock_qty <= 0) {
      removed.push(cartItem.name);
      return [];
    }
    if (current.price !== cartItem.price) priceChanged = true;
    return [{ ...current, quantity: Math.min(cartItem.quantity, current.stock_qty) }];
  });

  localStorage.setItem('cart', JSON.stringify(cart));
  return { cart, removed, priceChanged };
};

export const addToCart = (item, quantity = 1) => {
  const cart = getCart();
  const existingItemIndex = cart.findIndex((cartItem) => cartItem.item_id === item.item_id);
  
  if (existingItemIndex >= 0) {
    cart[existingItemIndex].quantity += quantity;
  } else {
    cart.push({ ...item, quantity });
  }
  
  localStorage.setItem('cart', JSON.stringify(cart));
  return cart;
};

export const removeFromCart = (itemId) => {
  const cart = getCart();
  const updatedCart = cart.filter((item) => item.item_id !== itemId);
  localStorage.setItem('cart', JSON.stringify(updatedCart));
  return updatedCart;
};

export const updateCartItemQuantity = (itemId, quantity) => {
  const cart = getCart();
  const itemIndex = cart.findIndex((item) => item.item_id === itemId);
  
  if (itemIndex >= 0) {
    if (quantity <= 0) {
      return removeFromCart(itemId);
    }
    cart[itemIndex].quantity = quantity;
    localStorage.setItem('cart', JSON.stringify(cart));
  }
  
  return cart;
};

export const clearCart = () => {
  localStorage.removeItem('cart');
  return [];
};

export const getCartTotal = () => {
  const cart = getCart();
  return cart.reduce((total, item) => total + (item.price * item.quantity), 0);
};

export const getCartItemCount = () => {
  const cart = getCart();
  return cart.reduce((count, item) => count + item.quantity, 0);
};
