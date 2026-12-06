# charts.R : one main chart and one companion chart per question.
# Reads ONLY the four serving tables. No other schema is queried.
# Connection: standard libpq env vars (PGHOST, PGPORT, PGDATABASE, PGUSER, PGPASSWORD, PGSSLMODE=require for RDS).
# Fallback: CSV exports of the same tables in SERVING_CSV_DIR (for a laptop that cannot reach RDS).
suppressPackageStartupMessages({library(ggplot2);library(dplyr);library(scales);library(DBI)})
tabs <- c("q1_zip_supply","q2_short_listings","q3_midterm_supply","q4_zip_outcomes")
read_serving <- function() {
  if (nzchar(Sys.getenv("PGHOST"))) {
    con <- if (requireNamespace("RPostgres", quietly=TRUE)) dbConnect(RPostgres::Postgres(), bigint="numeric")
           else dbConnect(RPostgreSQL::PostgreSQL(), host=Sys.getenv("PGHOST"), port=as.integer(Sys.getenv("PGPORT","5432")),
                          dbname=Sys.getenv("PGDATABASE"), user=Sys.getenv("PGUSER"), password=Sys.getenv("PGPASSWORD"))
    on.exit(dbDisconnect(con))
    setNames(lapply(tabs, function(t) dbGetQuery(con, paste0("SELECT * FROM serving.", t))), tabs)
  } else {
    d <- Sys.getenv("SERVING_CSV_DIR","serving_csv")
    setNames(lapply(tabs, function(t) read.csv(file.path(d, paste0(t,".csv")), colClasses=c(modzcta="character"))), tabs)
  }
}
S <- read_serving(); q1 <- S$q1_zip_supply; q2 <- S$q2_short_listings; q3 <- S$q3_midterm_supply; q4 <- S$q4_zip_outcomes
INK <- "#191919"; INK2 <- "#666666"; BLUE <- "#257de0"; ORANGE <- "#f47230"
th <- theme_minimal(base_size=17) + theme(text=element_text(colour=INK), axis.text=element_text(colour=INK2),
  panel.grid.minor=element_blank(), legend.position="top", legend.title=element_blank(),
  plot.title=element_text(face="bold", size=21), plot.subtitle=element_text(colour=INK2, size=15),
  plot.caption=element_text(colour=INK2, size=11), plot.title.position="plot")
cap <- "Source: serving tables in PostgreSQL (Inside Airbnb Sep 14, 2026; NYC OSE Nov 2, 2026)."
out <- list()

## Q1 — active short-stay listings vs valid registrations, by borough
b1 <- q1 |> filter(!is.na(borough)) |> group_by(borough) |>
  summarise(`Active short-stay listings`=sum(active_short_listings), `Valid registrations`=sum(valid_registrations), .groups="drop")
lv <- b1$borough[order(-b1$`Active short-stay listings`)]
l1 <- tidyr::pivot_longer(b1, -borough) |> mutate(borough=factor(borough, levels=lv))
p1 <- ggplot(l1, aes(borough, value, fill=name)) + geom_col(position=position_dodge(.8), width=.74, colour="white", linewidth=.6) +
  geom_text(aes(label=comma(value)), position=position_dodge(.8), vjust=-.4, size=5, colour=INK) +
  scale_fill_manual(values=c(BLUE, ORANGE)) + scale_y_continuous(labels=comma, expand=expansion(c(0,.1))) +
  labs(title="Q1  Listings vs valid registrations",
       subtitle=sprintf("Manhattan: %.1f listings per registration; other boroughs below 1",
                        with(b1[b1$borough=="Manhattan",], `Active short-stay listings`/`Valid registrations`)),
       x=NULL, y=NULL, caption=cap) + th + theme(panel.grid.major.x=element_blank())
ggsave("Q1_main.png", p1, width=8, height=7.2, dpi=120, bg="white")

## Q2 — share potentially unregistered, by host portfolio and room type
u <- function(df, g) df |> group_by(g=.data[[g]]) |> summarise(share=mean(match_category=="potentially unregistered"), n=n(), .groups="drop")
d2 <- bind_rows(u(q2,"host_size") |> mutate(dim="By host portfolio"),
                u(q2 |> filter(room_type %in% c("Private room","Entire home/apt")),"room_type") |> mutate(dim="By room type")) |>
  mutate(g=factor(g, levels=rev(c("1 listing","2-5 listings","6+ listings","Private room","Entire home/apt"))))
tot <- mean(q2$match_category=="potentially unregistered")
p2 <- ggplot(d2, aes(share, g)) + geom_col(fill="#6a4ce2", width=.62) +
  geom_text(aes(label=sprintf("%s  (n=%s)", percent(share,.1), comma(n))), hjust=-.06, size=5, colour=INK) +
  facet_grid(dim~., scales="free_y", space="free_y") +
  scale_x_continuous(labels=percent, limits=c(0,.34), expand=c(0,0)) +
  labs(title="Q2  Potentially unregistered share",
       subtitle=sprintf("%s of %s active short-stay listings (%s) match no registration", comma(sum(q2$match_category=="potentially unregistered")), comma(nrow(q2)), percent(tot,.1)),
       x=NULL, y=NULL, caption="Exempt is not a match. Unmatched = potentially unregistered, not a confirmed violation.") +
  th + theme(panel.grid.major.y=element_blank(), strip.text=element_text(face="bold", size=15))
ggsave("Q2_main.png", p2, width=8, height=7.2, dpi=120, bg="white")

## Q3 — share of 30+ night listings over four snapshots, citywide and where it concentrates
n3 <- q3 |> filter(group_type=="neighbourhood")
city <- n3 |> group_by(snapshot_date) |> summarise(share=sum(active_30plus)/sum(active_listings), n30=sum(active_30plus), .groups="drop") |> mutate(area="Citywide")
top <- n3 |> filter(snapshot_date==max(snapshot_date)) |> slice_max(active_30plus, n=4) |> pull(group_key)
nb <- n3 |> filter(group_key %in% top) |> transmute(snapshot_date, share=share_30plus, n30=active_30plus, area=sub(".* / ","",group_key))
d3 <- bind_rows(city, nb) |> mutate(snapshot_date=as.Date(snapshot_date), area=factor(area, levels=c("Citywide", sub(".* / ","",top))))
COL3 <- setNames(c(INK, BLUE, ORANGE, "#00b894", "#f2a600"), levels(d3$area))
lab3 <- d3 |> filter(snapshot_date==max(snapshot_date)) |> arrange(share)
lab3$ly <- lab3$share; for (i in seq_len(nrow(lab3))[-1]) lab3$ly[i] <- max(lab3$ly[i], lab3$ly[i-1] + .022)
p3 <- ggplot(d3, aes(snapshot_date, share, colour=area)) + geom_line(aes(linewidth=area=="Citywide")) + geom_point(size=3.2) +
  geom_text(data=lab3, aes(y=ly, label=sprintf("%s  %s (%s)", area, percent(share,1), comma(n30))), hjust=-.06, size=5, show.legend=FALSE) +
  scale_linewidth_manual(values=c(`TRUE`=2.2, `FALSE`=1.1), guide="none") + scale_colour_manual(values=COL3, guide="none") +
  scale_y_continuous(labels=percent, limits=c(.6,1)) +
  scale_x_date(date_labels="%b %Y", breaks=sort(unique(d3$snapshot_date)), expand=expansion(c(.04,.42))) +
  labs(title="Q3  Share of active listings requiring 30+ nights",
       subtitle=sprintf("Citywide %s (Dec 2025) to %s (Sep 2026); the four neighbourhoods with the most 30+ night listings",
                        percent(city$share[1],.1), percent(city$share[4],.1)), x=NULL, y=NULL, caption="Labels: share and count of active 30+ night listings, Sep 2026.") + th
ggsave("Q3_main.png", p3, width=16, height=7.2, dpi=120, bg="white")

## Q4 — direction check: rank correlations across ZIP areas, with bootstrap 95% intervals
z <- q4 |> filter(pop>=1000, modzcta!="99999") |> arrange(modzcta)   # fixed row order: bootstrap intervals reproducible
pairs <- list(c("unregistered_per_1k","illegal_hotel_per_1k"), c("unregistered_per_1k","noise_per_1k"), c("unregistered_per_1k","zori_growth"),
              c("midterm_per_1k","illegal_hotel_per_1k"), c("midterm_per_1k","noise_per_1k"), c("midterm_per_1k","zori_growth"))
nm <- c(unregistered_per_1k="Potentially unregistered short stays", midterm_per_1k="30+ night listings",
        illegal_hotel_per_1k="Illegal-hotel complaints", noise_per_1k="Residential noise complaints", zori_growth="Rent growth (ZORI)")
set.seed(815)
d4 <- do.call(rbind, lapply(pairs, function(p) { d <- na.omit(z[, p]); r <- cor(d[[1]], d[[2]], method="spearman")
  bs <- replicate(2000, { i <- sample(nrow(d), replace=TRUE); cor(d[[1]][i], d[[2]][i], method="spearman") })
  data.frame(x=nm[p[1]], y=nm[p[2]], rho=r, lo=quantile(bs,.025), hi=quantile(bs,.975), n=nrow(d)) }))
d4$y <- factor(d4$y, levels=rev(c("Illegal-hotel complaints","Residential noise complaints","Rent growth (ZORI)")))
d4$x <- factor(d4$x, levels=nm[c("unregistered_per_1k","midterm_per_1k")])
p4 <- ggplot(d4, aes(rho, y, colour=x)) + geom_vline(xintercept=0, colour=INK2) +
  geom_errorbarh(aes(xmin=lo, xmax=hi), height=.18, linewidth=1.1, position=position_dodge(.5)) +
  geom_point(size=4.5, position=position_dodge(.5)) +
  geom_text(aes(label=sprintf("%.2f", rho)), position=position_dodge(.5), vjust=-1.1, size=4.8, show.legend=FALSE) +
  scale_colour_manual(values=c(ORANGE, BLUE)) + scale_x_continuous(limits=c(-.4,.8)) +
  labs(title="Q4  Do complaints and rents move with unregistered or mid-term supply?",
       subtitle=sprintf("Spearman rank correlation across ZIP areas (per 1,000 residents), Mar 16 to Sep 14, 2026; bars = 95%% bootstrap interval; %d ZIPs, %d with rent data",
                        max(d4$n), min(d4$n)), x="Rank correlation (direction, not cause)", y=NULL, caption=cap) + th
ggsave("Q4_main.png", p4, width=16, height=7.2, dpi=120, bg="white")
write.csv(d4, "q4_correlations.csv", row.names=FALSE); print(d4)

## Companion charts. Same four tables, same theme. These are the second figure for each question.

## Q1 companion — ten ZIP areas with the most active short-stay listings
topz <- q1 |> slice_max(active_short_listings, n=10, with_ties=FALSE) |> arrange(active_short_listings)
topz$modzcta <- factor(topz$modzcta, levels=topz$modzcta)
tz <- topz |> tidyr::pivot_longer(c(active_short_listings, valid_registrations), names_to="series", values_to="value") |>
  mutate(series=recode(series, active_short_listings="Active short-stay listings", valid_registrations="Valid registrations"))
p1b <- ggplot(tz, aes(value, modzcta, fill=series)) +
  geom_col(position=position_dodge(.7), width=.66) +
  scale_fill_manual(values=c(BLUE, ORANGE)) + scale_x_continuous(labels=comma, expand=expansion(c(0,.08))) +
  labs(title="Ten ZIP areas with the most active short-stay listings",
       subtitle="September 14, 2026. Postal ZIPs folded into a MODZCTA are counted with that area.",
       x="Count inside the ZIP area", y=NULL, caption=cap) +
  th + theme(panel.grid.major.y=element_blank(), legend.position="right", plot.caption.position="plot")
ggsave("Q1_top_zips.png", p1b, width=8.4, height=5.2, dpi=140, bg="white")

## Q2 companion — unmatched share by borough (the main chart already shows host size and room type)
ord <- c("Manhattan","Brooklyn","Queens","Bronx","Staten Island")
b2 <- q2 |> group_by(borough) |>
  summarise(share=mean(match_category=="potentially unregistered"),
            n=n(), k=sum(match_category=="potentially unregistered"), .groups="drop") |>
  mutate(borough=factor(borough, levels=ord))
p2b <- ggplot(b2, aes(borough, share)) + geom_col(fill=BLUE, width=.62) +
  geom_text(aes(label=sprintf("%s (%s)", percent(share, .1), comma(k))), vjust=-.4, size=4.3, colour=INK) +
  scale_y_continuous(labels=percent, expand=expansion(mult=c(0, .16))) +
  labs(title="Q2  Unmatched share by borough",
       subtitle="Active short stays, September 14, 2026. Counts are unmatched listings.",
       x=NULL, y=NULL, caption=cap) +
  th + theme(panel.grid.major.x=element_blank(), legend.position="none")
ggsave("Q2_borough.png", p2b, width=8.2, height=5.0, dpi=140, bg="white")

## Q3 companion — twenty hosts with the most September 30-night listings
sep <- max(q3$snapshot_date)
h <- q3 |> filter(group_type=="host", snapshot_date==sep) |>
  slice_max(active_30plus, n=20, with_ties=FALSE) |> arrange(desc(active_30plus)) |> mutate(rank=row_number())
n30 <- q3 |> filter(group_type=="neighbourhood", snapshot_date==sep) |>
  summarise(n=sum(active_30plus), .groups="drop") |> pull(n)
p3b <- ggplot(h, aes(active_30plus, factor(rank, levels=rev(rank)))) + geom_col(fill=BLUE, width=.72) +
  scale_x_continuous(labels=comma, expand=expansion(c(0,.12))) +
  labs(title="Twenty largest hosts",
       subtitle=sprintf("%s of %s (%.1f%%), September 14", comma(sum(h$active_30plus)), comma(n30), 100*sum(h$active_30plus)/n30),
       x="Active 30-night listings", y="Rank") +
  th + theme(panel.grid.major.y=element_blank(), legend.position="none",
             plot.title=element_text(size=16), plot.subtitle=element_text(size=12), axis.text=element_text(size=11))
ggsave("Q3_top_hosts.png", p3b, width=5.4, height=7.4, dpi=140, bg="white")

## Q4 companion — each ZIP area, 30-night density against illegal-hotel complaints
sc <- q4 |> filter(pop>=1000, modzcta!="99999") |> arrange(modzcta)
p4b <- ggplot(sc, aes(midterm_per_1k, illegal_hotel_per_1k)) +
  geom_point(colour=BLUE, alpha=.72, size=2.3) +
  labs(title="30-night listings and illegal-hotel complaints",
       subtitle=sprintf("%d ZIP areas, population 1,000 or more. Rates per 1,000 residents.", nrow(sc)),
       x="Active 30-night listings per 1,000 residents",
       y="Illegal-hotel complaints per 1,000 residents", caption=cap) +
  th + theme(plot.title.position="panel", plot.caption.position="panel")
ggsave("Q4_scatter.png", p4b, width=8.2, height=5.4, dpi=140, bg="white")
