import { addToCart, addToCartWithConfirm, getCart, getCartTotal, syncCartWithMenu } from './cart';

const biryani = { item_id: 'b', name: 'Biryani', canteen_id: 'mba', price: 150, stock_qty: 5, available: true };
const coffee = { item_id: 'c', name: 'Coffee', canteen_id: 'mba', price: 40, stock_qty: 5, available: true };
const dosa = { item_id: 'd', name: 'Dosa', canteen_id: 'sopanam', price: 50, stock_qty: 5, available: true };

beforeEach(() => localStorage.clear());

test('a cart never mixes canteens', () => {
  window.confirm = () => false;
  expect(addToCartWithConfirm(biryani)).toBe(true);
  expect(addToCartWithConfirm(dosa)).toBe(false);
  expect(getCart().map((i) => i.item_id)).toEqual(['b']);

  window.confirm = () => true;
  expect(addToCartWithConfirm(dosa)).toBe(true);
  expect(getCart().map((i) => i.item_id)).toEqual(['d']);
});

test('sync updates prices, caps quantity and drops unavailable items', () => {
  addToCart(biryani, 4);
  addToCart(coffee, 1);
  const { removed, priceChanged } = syncCartWithMenu([
    { ...biryani, price: 160, stock_qty: 2 },
    { ...coffee, available: false },
  ]);
  expect(removed).toEqual(['Coffee']);
  expect(priceChanged).toBe(true);
  expect(getCartTotal()).toBe(320);
});
