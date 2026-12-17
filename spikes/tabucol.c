/* tabucol.c —— 确定性 TABUCOL（Galinier & Hao 1999）最小实现，第 68 轮已知着色复现用。
 * 修复：CSR 用 off[v-1]..off[v]；tabu 表按 (v*(k+1)+c) 索引；aspiration 允许优于历史最优的 tabu 步。
 * usage: tabucol <file.col> <k> <seed> <max_iters>
 * stdout: "RESULT solved|unsolved n k iters best <best_conflicts>" + "c <vertex> <color>"
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static unsigned long long rng_state;
static unsigned long long rnd(void) {
    rng_state = rng_state * 6364136223846793005ULL + 1442695040888963407ULL;
    return rng_state >> 33;
}

int main(int argc, char **argv) {
    if (argc < 5) { fprintf(stderr, "usage: %s file k seed max_iters\n", argv[0]); return 2; }
    const char *path = argv[1];
    int k = atoi(argv[2]);
    rng_state = (unsigned long long)atoll(argv[3]) + 1ULL;
    long long maxit = atoll(argv[4]);

    FILE *f = fopen(path, "r");
    if (!f) { perror("open"); return 2; }
    char line[1024];
    int n = 0; long long m_decl = 0;
    while (fgets(line, sizeof line, f)) {
        if (line[0] == 'p') {
            int a; long long b;
            if (sscanf(line, "p edge %d %lld", &a, &b) == 2 ||
                sscanf(line, "p col %d %lld", &a, &b) == 2) {
                n = a; m_decl = b; break;
            }
        }
    }
    if (n <= 0) { fprintf(stderr, "no p line\n"); return 2; }
    int *eu = malloc(sizeof(int) * (m_decl + 4096));
    int *ev = malloc(sizeof(int) * (m_decl + 4096));
    long long mc = 0;
    rewind(f);
    while (fgets(line, sizeof line, f)) {
        if (line[0] == 'e') {
            int a, b;
            if (sscanf(line + 1, "%d %d", &a, &b) == 2) { eu[mc] = a; ev[mc] = b; mc++; }
        }
    }
    fclose(f);

    int *deg = calloc(n + 1, sizeof(int));
    for (long long i = 0; i < mc; i++) { deg[eu[i]]++; deg[ev[i]]++; }
    int *off = malloc(sizeof(int) * (n + 2));
    off[0] = 0;
    for (int v = 1; v <= n; v++) off[v] = off[v - 1] + deg[v];
    int *adj = malloc(sizeof(int) * (off[n] + 1));
    int *fill = calloc(n + 1, sizeof(int));
    for (long long i = 0; i < mc; i++) {
        int a = eu[i], b = ev[i];
        adj[off[a - 1] + fill[a]++] = b;
        adj[off[b - 1] + fill[b]++] = a;
    }
    free(eu); free(ev); free(deg); free(fill);

    int *color = malloc(sizeof(int) * (n + 1));
    int *gamma = calloc(n + 1, sizeof(int));
    int stride = k + 1;
    long long *tabu = calloc((size_t)(n + 1) * stride, sizeof(long long));
    for (int v = 1; v <= n; v++) color[v] = 1 + (int)(rnd() % (unsigned)k);
    long long total = 0;
    for (int v = 1; v <= n; v++) {
        int c = 0;
        for (int j = off[v - 1]; j < off[v]; j++) if (color[adj[j]] == color[v]) c++;
        gamma[v] = c;
    }
    for (int v = 1; v <= n; v++) total += gamma[v];
    total /= 2;
    long long it = 0;
    long long best_total = total;
    int *best = malloc(sizeof(int) * (n + 1));
    memcpy(best, color, sizeof(int) * (n + 1));
    int *conf = malloc(sizeof(int) * (n + 1));

    while (total > 0 && it < maxit) {
        it++;
        int nc = 0;
        for (int v = 1; v <= n; v++) if (gamma[v] > 0) conf[nc++] = v;
        if (nc == 0) break;
        /* 随机冲突边 (u,w)：随机冲突点 + 其同色邻居 */
        int u = conf[rnd() % (unsigned)nc];
        int w = -1;
        int degu = off[u] - off[u - 1];
        if (degu > 0) {
            int start = (int)(rnd() % (unsigned)degu);
            for (int t = 0; t < degu; t++) {
                int cand = adj[off[u - 1] + (start + t) % degu];
                if (color[cand] == color[u]) { w = cand; break; }
            }
        }
        int nodes[2]; int nn2;
        if (w >= 0) { nodes[0] = u; nodes[1] = w; nn2 = 2; }
        else { nodes[0] = u; nn2 = 1; }
        int v = -1, newc = -1;
        int bestd = 1 << 30;
        for (int t = 0; t < nn2; t++) {
            int node = nodes[t];
            int cur = color[node];
            for (int c = 1; c <= k; c++) {
                if (c == cur) continue;
                int cnt = 0;
                for (int j = off[node - 1]; j < off[node]; j++) if (color[adj[j]] == c) cnt++;
                int d = cnt - gamma[node];
                int is_tabu = tabu[(size_t)node * stride + c] > it;
                if (is_tabu && !(total + d < best_total)) continue;
                if (d < bestd || (d == bestd && (rnd() & 1))) { bestd = d; v = node; newc = c; }
            }
        }
        if (v < 0) {
            /* 全 tabu：清空 u 的 tabu 行后重选 */
            int node = u;
            memset(&tabu[(size_t)node * stride], 0, sizeof(long long) * stride);
            int cur = color[node];
            for (int c = 1; c <= k; c++) {
                if (c == cur) continue;
                int cnt = 0;
                for (int j = off[node - 1]; j < off[node]; j++) if (color[adj[j]] == c) cnt++;
                int d = cnt - gamma[node];
                if (d < bestd || (d == bestd && (rnd() & 1))) { bestd = d; v = node; newc = c; }
            }
        }
        int cur = color[v];
        for (int j = off[v - 1]; j < off[v]; j++) {
            int x = adj[j];
            if (color[x] == cur) { gamma[x]--; total--; }
            else if (color[x] == newc) { gamma[x]++; total++; }
        }
        gamma[v] += bestd;
        color[v] = newc;
        int tenure = (int)(0.6 * (double)nc) + 1 + (int)(rnd() % 10);
        tabu[(size_t)v * stride + cur] = it + tenure;
        if (total < best_total) { best_total = total; memcpy(best, color, sizeof(int) * (n + 1)); }
    }
    int *out = (total == 0) ? color : best;
    fprintf(stdout, "RESULT %s %d %d %lld best %lld\n",
            total == 0 ? "solved" : "unsolved", n, k, it, best_total);
    for (int v = 1; v <= n; v++) fprintf(stdout, "c %d %d\n", v, out[v]);
    return total == 0 ? 0 : 1;
}
