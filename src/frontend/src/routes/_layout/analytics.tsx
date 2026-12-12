import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { createFileRoute, redirect } from "@tanstack/react-router"

import {
  type AgentDashboard,
  type AgentRunAudit,
  AnalyticsService,
  type ExperimentDashboard,
  type FunnelDashboard,
  LearningToRankService,
  type RankingDeploymentPublic,
  type RankingExperimentDashboard,
  UsersService,
} from "@/client"
import { Button } from "@/components/ui/button"
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card"
import useCustomToast from "@/hooks/useCustomToast"
import { handleError } from "@/utils"

export const Route = createFileRoute("/_layout/analytics")({
  component: PilotAnalytics,
  beforeLoad: async () => {
    const { data: user } = await UsersService.readUserMe()
    if (!user.is_superuser) throw redirect({ to: "/" })
  },
  head: () => ({ meta: [{ title: "Pilot Analytics" }] }),
})

const percent = (value: number) => `${(value * 100).toFixed(1)}%`
const duration = (value: number | null) =>
  value === null ? "—" : `${(value / 60).toFixed(1)} 分钟`

function MetricCard({
  title,
  value,
  hint,
}: {
  title: string
  value: string | number
  hint: string
}) {
  return (
    <Card>
      <CardHeader className="pb-2">
        <CardDescription>{title}</CardDescription>
        <CardTitle className="text-3xl">{value}</CardTitle>
      </CardHeader>
      <CardContent className="text-muted-foreground text-xs">
        {hint}
      </CardContent>
    </Card>
  )
}

function FailureSlices({
  title,
  rows,
}: {
  title: string
  rows: Record<string, Record<string, number>>
}) {
  return (
    <Card>
      <CardHeader>
        <CardTitle>{title}</CardTitle>
        <CardDescription>权限过滤后的匹配与失败原因</CardDescription>
      </CardHeader>
      <CardContent className="space-y-3">
        {Object.entries(rows).length === 0 ? (
          <p className="text-muted-foreground text-sm">暂无数据</p>
        ) : (
          Object.entries(rows).map(([name, metrics]) => (
            <div
              className="grid grid-cols-4 gap-2 border-b pb-2 text-sm last:border-0"
              key={name}
            >
              <span className="truncate font-medium">{name}</span>
              <span>需求 {metrics.requests ?? 0}</span>
              <span>无候选 {metrics.no_candidate ?? 0}</span>
              <span>未连接 {metrics.no_connection ?? 0}</span>
            </div>
          ))
        )}
      </CardContent>
    </Card>
  )
}

function RunAuditList({ runs }: { runs: AgentRunAudit[] }) {
  return (
    <Card>
      <CardHeader>
        <CardTitle>最近 Agent Run</CardTitle>
        <CardDescription>状态、卡点、工具、Token 与费用审计</CardDescription>
      </CardHeader>
      <CardContent className="space-y-3">
        {runs.slice(0, 10).map((run) => (
          <div className="rounded-lg border p-3 text-sm" key={run.run_id}>
            <div className="flex flex-wrap justify-between gap-2">
              <span className="font-medium">{run.status}</span>
              <span className="text-muted-foreground">
                {run.input_tokens + run.output_tokens} tokens · $
                {run.estimated_cost.toFixed(4)}
              </span>
            </div>
            <p className="text-muted-foreground mt-1">
              工具：{run.completed_actions.join("、") || "无"}；最后步骤：
              {run.last_step ?? "无"}
              {run.waiting_reason ? `；卡点：${run.waiting_reason}` : ""}
            </p>
          </div>
        ))}
      </CardContent>
    </Card>
  )
}

function PilotAnalytics() {
  const queryClient = useQueryClient()
  const { showErrorToast, showSuccessToast } = useCustomToast()
  const funnel = useQuery<FunnelDashboard>({
    queryKey: ["analytics", "funnel"],
    queryFn: async () => (await AnalyticsService.getMatchingFunnel()).data,
  })
  const agent = useQuery<AgentDashboard>({
    queryKey: ["analytics", "agent"],
    queryFn: async () => (await AnalyticsService.getAgentDashboard()).data,
  })
  const audits = useQuery<AgentRunAudit[]>({
    queryKey: ["analytics", "agent-runs"],
    queryFn: async () => (await AnalyticsService.getAgentRunAudits()).data,
  })
  const experiment = useQuery<ExperimentDashboard>({
    queryKey: ["analytics", "experiment", "pilot-agent-vs-form"],
    queryFn: async () =>
      (
        await AnalyticsService.getExperimentDashboard({
          path: { experiment_key: "pilot-agent-vs-form" },
        })
      ).data,
  })
  const deployment = useQuery<RankingDeploymentPublic | null>({
    queryKey: ["learning", "deployment"],
    queryFn: async () =>
      (await LearningToRankService.toRankGetCurrentDeployment()).data,
  })
  const rankingExperiment = useQuery<RankingExperimentDashboard>({
    queryKey: ["analytics", "ranking-experiment"],
    queryFn: async () =>
      (await AnalyticsService.getRankingExperimentDashboard()).data,
  })
  const rollback = useMutation({
    mutationFn: async () => {
      if (!deployment.data) throw new Error("当前没有排序部署")
      return LearningToRankService.toRankPostRollbackRules({
        body: {
          expected_version: deployment.data.version,
          reason: "管理员从试点仪表盘一键回滚",
        },
      })
    },
    onSuccess: () => {
      showSuccessToast("已回滚到确定性规则排序")
      queryClient.invalidateQueries({ queryKey: ["learning", "deployment"] })
    },
    onError: handleError.bind(showErrorToast),
  })

  if (
    funnel.isLoading ||
    agent.isLoading ||
    audits.isLoading ||
    experiment.isLoading ||
    deployment.isLoading ||
    rankingExperiment.isLoading
  ) {
    return <p className="text-muted-foreground">正在加载试点指标…</p>
  }
  if (
    !funnel.data ||
    !agent.data ||
    !audits.data ||
    !experiment.data ||
    !rankingExperiment.data
  ) {
    return <p className="text-destructive">指标加载失败</p>
  }

  return (
    <div className="flex flex-col gap-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight">试点综合评测</h1>
        <p className="text-muted-foreground">
          匹配漏斗、Agent 质量、成本、延迟和失败切片
        </p>
      </div>
      <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-4">
        <MetricCard
          title="获得候选的需求"
          value={`${funnel.data.requests_with_candidates}/${funnel.data.request_count}`}
          hint="至少一次 MatchRun 产生候选"
        />
        <MetricCard
          title="有效 Connection"
          value={funnel.data.valid_connection_count}
          hint="接受连接或报告有效真人交流"
        />
        <MetricCard
          title="首次候选平均耗时"
          value={duration(funnel.data.average_seconds_to_first_candidate)}
          hint="从需求创建到首个候选"
        />
        <MetricCard
          title="Agent 任务完成率"
          value={percent(agent.data.completion_rate)}
          hint={`${agent.data.run_count} 次运行，${agent.data.total_tokens} tokens`}
        />
      </div>
      <Card>
        <CardHeader>
          <CardTitle>学习排序部署</CardTitle>
          <CardDescription>
            指标门禁、稳定分流与规则排序安全回退
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-4">
            <div className="text-sm">
              <p className="font-medium">
                {deployment.data?.mode === "MODEL"
                  ? "LambdaRank 灰度"
                  : "规则排序"}
              </p>
              <p className="text-muted-foreground">
                流量 {deployment.data?.traffic_percentage ?? 0}% · 部署版本{" "}
                {deployment.data?.version ?? "未创建"}
              </p>
            </div>
            <Button
              disabled={deployment.data?.mode !== "MODEL" || rollback.isPending}
              onClick={() => rollback.mutate()}
              variant="destructive"
            >
              {rollback.isPending ? "正在回滚…" : "一键回滚到规则排序"}
            </Button>
          </div>
          <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
            {Object.entries(rankingExperiment.data.variants).map(
              ([variant, metric]) => (
                <div className="rounded-lg border p-3 text-sm" key={variant}>
                  <p className="font-medium">{variant}</p>
                  <p className="text-muted-foreground mt-1">
                    {metric.run_count} 次 · 有候选{" "}
                    {percent(metric.candidate_rate)} · 邀请{" "}
                    {percent(metric.invitation_rate)} · 接受{" "}
                    {percent(metric.acceptance_rate)}
                  </p>
                </div>
              ),
            )}
          </div>
        </CardContent>
      </Card>
      <div className="grid gap-4 xl:grid-cols-2">
        <FailureSlices title="按圈层" rows={funnel.data.by_circle} />
        <FailureSlices title="按需求类型" rows={funnel.data.by_request_type} />
      </div>
      <Card>
        <CardHeader>
          <CardTitle>Agent 与表单对照</CardTitle>
          <CardDescription>
            发布完成率、有效 Connection 率与完成时间
          </CardDescription>
        </CardHeader>
        <CardContent className="grid gap-4 md:grid-cols-2">
          {(["agent", "form"] as const).map((variant) => {
            const metric = experiment.data[variant]
            return (
              <div className="rounded-lg border p-4" key={variant}>
                <h3 className="font-semibold">
                  {variant === "agent" ? "Agent 组" : "表单组"}
                </h3>
                <p className="text-muted-foreground mt-2 text-sm">
                  {metric.request_count} 个需求 · 发布完成率{" "}
                  {percent(metric.publish_completion_rate)} · 有效连接率{" "}
                  {percent(metric.valid_connection_rate)}
                </p>
                <p className="text-muted-foreground mt-1 text-sm">
                  平均发布 {duration(metric.average_seconds_to_publish)} ·
                  平均有效连接{" "}
                  {duration(metric.average_seconds_to_valid_connection)}
                </p>
              </div>
            )
          })}
        </CardContent>
      </Card>
      <RunAuditList runs={audits.data} />
    </div>
  )
}
