#!/usr/bin/perl
# Installed as /usr/sbin/policy-rc.d (root:root 0755) on the data server.
#
# invoke-rc.d and deb-systemd-invoke ask this before a package's maintainer script
# starts, stops or restarts a service. needrestart's override only covers needrestart's
# own pass, so an upgrade of mysql-server itself still bounced MySQL (2026-12-08 06:09).
# Exit 101 means "not now": invoke-rc.d then exits 0, so the upgrade still completes and
# the old daemon keeps running until someone restarts it by hand.
#
# The units come from the needrestart drop-in, so the two lists cannot drift.
# KTP_ALLOW_SERVICE_RESTART=1 in apt's environment lets a supervised upgrade restart them.
use strict;
use warnings;

my $conf = $ENV{KTP_NO_AUTO_RESTART_CONF} // '/etc/needrestart/conf.d/50-ktp-no-auto-restart.conf';

# reload and rotate keep the process; status must answer, or invoke-rc.d reports "unknown".
my %deferred = map { $_ => 1 } qw(start stop restart try-restart force-reload force-stop upgrade);

my $quiet = grep { $_ eq '--quiet' } @ARGV;
my @args = grep { !/^--/ } @ARGV;
my ($id, $actions) = @args;

exit 0 if ($ENV{KTP_ALLOW_SERVICE_RESTART} // '') eq '1';
exit 0 unless defined $id && defined $actions;

my @wanted = grep { $deferred{$_} } map { s/^\(|\)$//gr } split ' ', $actions;
exit 0 unless @wanted;

my $unit = $id =~ /\.(service|socket|timer|path|target)$/ ? $id : "$id.service";

# Fail open: without the list this box behaves exactly as it did before the file existed.
our %nrconf;
$nrconf{override_rc} = {};
my $src = do {
    local $/;
    open(my $fh, '<', $conf) or do {
        warn "policy-rc.d: cannot read $conf ($!); allowing $actions $unit\n";
        exit 0;
    };
    <$fh>;
};
eval $src;
if ($@) {
    warn "policy-rc.d: cannot parse $conf; allowing $actions $unit\n";
    exit 0;
}

for my $re (keys %{ $nrconf{override_rc} }) {
    next if $nrconf{override_rc}{$re};
    next unless $unit =~ /$re/;
    print STDERR "policy-rc.d: deferring '@wanted' of $unit; restart it by hand "
      . "(see ktp-pending-restarts)\n" unless $quiet;
    exit 101;
}
exit 0;
