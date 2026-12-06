// Base class for all games. A game only renders; it never decides logic.
export class GameBase {
  constructor(ctx) { this.ctx = ctx; this.scene = ctx.scene; this.camera = ctx.camera; this.renderer = ctx.renderer; this.canvas = ctx.canvas; }
  init() {}
  onEvent(event) {}
  onAction(action) {}
  update(dt) {}
  onResize(w, h) {}
  dispose() {}
}
