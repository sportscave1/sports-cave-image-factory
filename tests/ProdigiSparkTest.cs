using System;
class SparkTest {
    static int Main() {
        var t = new DateTime(2026,12,12,11,53,21);
        string label = "From: Prodigi, Subject: Prodigi verification code: 012345, Date: 12 Dec, 11:53 AM";
        if (ProdigiSpark.MatchSubject(label,t,t) != "012345") return 1;
        foreach (var bad in new[] { label.Replace("From: Prodigi","From: Shop"),label.Replace("11:53","11:52"),
            label.Replace("11:53","11:54"),label.Replace("12 Dec","11 Dec"),label.Replace("012345","1234567"),
            label.Replace("Subject: ","Subject: Re: ") })
            if (ProdigiSpark.MatchSubject(bad,t,t)!=null) return 2;
        if (ProdigiSpark.MatchSubject(label,t,t.AddMinutes(4))!=null) return 3;
        Console.WriteLine("Synthetic Spark checks passed.");
        return 0;
    }
}
