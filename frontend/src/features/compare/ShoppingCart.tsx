import { useTask, useView } from "../../app/store";
import { Overlay } from "../../components/ConfirmDialog";
import type { Item } from "../catalog/types";
import { money } from "../catalog/formatters";
import { ProductArt } from "../catalog/ProductArt";

export function CartButton({ item }: { item: Item }) {
  const { task, addToCart } = useTask();
  const selected = task.cart?.some((v) => v.versionId === item.versionId);
  const label = selected ? "已加入购物车" : "加入购物车";
  return (
    <button
      className="add-cart"
      aria-label={item.versionId + " " + label}
      title={label}
      disabled={selected}
      onClick={() => addToCart(item)}
    >
      <svg viewBox="0 0 24 24" aria-hidden="true">
        <path d={selected ? "M5 12l5 5L20 6" : "M5 12h14M12 5v14"} />
      </svg>
    </button>
  );
}

export function ShoppingCart() {
  const { task, update, temporary } = useTask();
  const { view, display } = useView();
  if (!view.cartOpen) return null;
  const cart = task.cart ?? [];
  const close = () => display({ cartOpen: false });
  return (
    <Overlay drawer title="购物车" close={close}>
      <div className="bar">
        <h2>购物车 · {cart.length}</h2>
        <button onClick={close}>关闭购物车 ×</button>
      </div>
      <p className="note">
        {temporary
          ? "临时模式，退出后清空。"
          : "保存在当前浏览器，随本机任务一起清除。"}
        仅供选购记录，参考价为加入时的快照，不能下单。
      </p>
      {cart.length === 0 ? (
        <p className="empty">购物车还是空的。点击商品右上角的加号即可加入。</p>
      ) : (
        cart.map((item) => (
          <div key={item.versionId} className="cart-line">
            <ProductArt item={item} />
            <div>
              <small>{item.versionId}</small>
              <h3>{item.name}</h3>
              <span>
                {item.category === "switch" ? item.units + " 包 · " : ""}
                {money(item.subtotalFen)}
              </span>
            </div>
            <button
              className="link"
              aria-label={"移除 " + item.versionId}
              onClick={() =>
                update({
                  cart: cart.filter((v) => v.versionId !== item.versionId),
                })
              }
            >
              移除
            </button>
          </div>
        ))
      )}
      {cart.length > 0 && (
        <div className="bar mt-4">
          <b>参考合计</b>
          <strong>
            {cart.some((i) => i.subtotalFen == null)
              ? "含待核价商品"
              : money(cart.reduce((sum, i) => sum + (i.subtotalFen ?? 0), 0))}
          </strong>
        </div>
      )}
    </Overlay>
  );
}
