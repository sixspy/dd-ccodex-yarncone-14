(function () {
  window.ShiftDigest = {
    data() {
      return { board: null, cuts: [], err: "" };
    },
    methods: {
      async load() {
        try {
          const [b, p] = await Promise.all([YarnApi.shiftBoard(), YarnApi.pendingCuts()]);
          this.board = b;
          this.cuts = p.items || [];
        } catch (e) {
          this.err = e.message;
        }
      },
    },
    mounted() {
      this.load();
    },
    template:
      '<div class="panel">' +
      '<div class="panel-head">班次摘要与裁切口</div>' +
      '<p class="err" v-if="err" style="padding:0 16px">{{ err }}</p>' +
      '<div class="detail-grid" v-if="board">' +
      '<div><h3>在制概况</h3>' +
      '<div class="kv" v-for="(cnt, st) in board.digest.by_status" :key="st">' +
      '<span class="k">{{ st }}</span><span>{{ cnt }} 批</span></div>' +
      '<p>含水偏高 {{ board.digest.moist_high }} 批 · 色牢待回 {{ board.digest.colorfast_wait }} 批</p></div>' +
      '<div><h3>待实现裁切（{{ cuts.length }}）</h3>' +
      '<ul style="font-size:0.85rem;max-height:360px;overflow:auto;padding-left:18px">' +
      '<li v-for="c in cuts" :key="c.id">{{ c.label }}</li></ul></div></div>' +
      '<div class="panel" style="margin:0 16px 16px">' +
      '<h3 style="padding:12px 16px 0">班次米数差（上下筒须同笔对齐）</h3>' +
      '<p style="padding:0 16px;color:var(--muted);font-size:0.85rem">' +
      '未对齐批 {{ board.digest.meter_skew_lot_count }} 批 · 米数差合计 {{ board.digest.meter_delta_total }} m，差额公开露出，禁止抹平</p>' +
      '<div class="table-wrap"><table class="data"><thead><tr>' +
      '<th>纱批</th><th>上筒米数</th><th>下筒米数</th><th>米数差</th><th>米数事务号</th><th>对齐灯</th>' +
      '</tr></thead><tbody>' +
      '<tr v-for="r in board.meter_deltas" :key="r.lot_id">' +
      '<td>{{ r.lot_code }}</td>' +
      '<td>{{ r.upper_meters === null || r.upper_meters === undefined ? "—" : Number(r.upper_meters).toFixed(0) + " m" }}</td>' +
      '<td>{{ r.lower_meters === null || r.lower_meters === undefined ? "—" : Number(r.lower_meters).toFixed(0) + " m" }}</td>' +
      '<td :class="r.meters_aligned === false ? \'meter-bad\' : \'\'">' +
      '{{ r.meter_delta === null || r.meter_delta === undefined ? "—" : Number(r.meter_delta).toFixed(1) + " m" }}</td>' +
      '<td>{{ r.meters_txn_id || "—" }}</td>' +
      '<td><span :class="r.meters_aligned === true ? \'lamp lamp-ok\' : \'lamp lamp-bad\'"></span> ' +
      '{{ r.meters_aligned === true ? "已对齐" : "未对齐" }}</td>' +
      '</tr><tr v-if="!board.meter_deltas.length"><td colspan="6">暂无米数账</td></tr>' +
      '</tbody></table></div></div></div>',
  };
})();