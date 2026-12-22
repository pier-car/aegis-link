// Offline identification of a sailplane sink polar, using only speed and variometer data.
#include <Eigen/Dense>
#include <array>
#include <cmath>
#include <iomanip>
#include <iostream>
#include <stdexcept>
#include <string>
#include <sstream>

using Vec = Eigen::Vector3d;
using Mat = Eigen::Matrix3d;
constexpr double s0 = .66, v0 = 23., air_var = .21*.21, R = .07*.07;
enum Method { KF, EKF, UKF };
constexpr std::array<Method,3> methods{KF,EKF,UKF};

struct Polar {
    Method method;
    Vec x = Vec::Zero();
    Mat P = Vec(.14*.14, .065*.065, air_var).asDiagonal();
    double nis = -1; // sentinel for a missing reading

    explicit Polar(Method m): method(m) {
        if (m != KF) return;
        // Exact first two moments of the two lognormal polar coefficients.
        Eigen::Matrix2d L;
        L << 1,-3, 1,1;
        const Eigen::Matrix2d C = L * P.topLeftCorner<2,2>() * L.transpose();
        x << s0/4*std::exp(C(0,0)/2), 3*s0/4*std::exp(C(1,1)/2), 0;
        for(int i=0;i<2;++i) for(int j=0;j<2;++j)
            P(i,j) = x(i)*x(j)*std::expm1(C(i,j));
    }

    // x for EKF/UKF: log(minimum sink/s0), log(speed at minimum sink/v0), air rise.
    static double observation(const Vec& u, double speed, Vec* jac=nullptr) {
        const double r = speed/(v0*std::exp(u[1]));
        const double scale = s0*std::exp(u[0])/4;
        const double parasitic = scale*r*r*r, induced = 3*scale/r;
        if(jac) *jac << parasitic+induced, induced-3*parasitic, -1;
        return parasitic+induced-u[2];
    }

    void sample(double dt, double v, bool present, double z) {
        const double a = std::exp(-dt/12.);
        x[2] *= a;
        P.row(2) *= a;
        P.col(2) *= a;
        P(2,2) += air_var*(1-a*a);
        nis = -1;
        if(!present) return;
        double mean = 0., S = R;
        Vec cross = Vec::Zero(), H = Vec::Zero();
        if(method == UKF) {
            // Scaled unscented transform: alpha=1, beta=2, kappa=0.
            Eigen::LLT<Mat> root(3*P);
            if(root.info()!=Eigen::Success) throw std::runtime_error("invalid sigma spread");
            const Mat D = root.matrixL();
            std::array<double,6> y{};
            for(int i=0;i<6;++i) {
                y[i] = observation(x+(i<3?1.:-1.)*D.col(i%3), v);
                mean += y[i]/6.;
            }
            const double central = observation(x,v)-mean;
            S += 2*central*central;
            for(int i=0;i<6;++i) {
                const double dy = y[i]-mean;
                S += dy*dy/6.;
                cross += (i<3?1.:-1.)*D.col(i%3)*(dy/6.);
            }
        } else {
            if(method == EKF) mean = observation(x,v,&H);
            else {
                const double r = v/v0;
                H << r*r*r, 1/r, -1;
                mean = H.dot(x);
            }
            cross = P*H;
            S += H.dot(cross);
        }
        if(!(S>0.) || !std::isfinite(S)) throw std::runtime_error("invalid observation variance");
        const Vec K = cross/S;
        x += K*(z-mean);
        nis = (z-mean)*(z-mean)/S;
        if(method == UKF) P -= K*cross.transpose();
        else {
            const Mat M = Mat::Identity()-K*H.transpose();
            P = M*P*M.transpose() + R*K*K.transpose();
        }
        P = (0.5*(P+P.transpose())).eval();
        if(!P.allFinite() || !x.allFinite() || !std::isfinite(nis)
           || P.llt().info()!=Eigen::Success) throw std::runtime_error("invalid posterior");
    }
};

int main(int argc,char** argv) {
    std::cout << std::setprecision(17);
    if(argc==2 && std::string(argv[1])=="--check") {
        for(double v: {21.,26.,37.}) for(double t: {-.2,0.,.15}) {
            Vec u(t,t*.4,-.14), j;
            Polar::observation(u,v,&j);
            for(int i=0;i<3;++i) {
                Vec e=Vec::Zero(); e[i]=1e-6;
                double fd=(Polar::observation(u+e,v)-Polar::observation(u-e,v))/2e-6;
                if(std::abs(fd-j[i])>1e-8) return 1;
            }
        }
        for(const auto m: methods) {
            Polar f(m);
            f.sample(0,26,true,.8);
            const Vec x=f.x; const Mat cov=f.P;
            f.sample(16,26,false,500);
            if(!f.x.head<2>().isApprox(x.head<2>()) || f.nis!=-1 ||
               !f.P.topLeftCorner<2,2>().isApprox(cov.topLeftCorner<2,2>())) return 1;
        }
        return 0;
    }
    if(argc!=1) return 2;
    std::array<Polar,3> f{Polar(KF),Polar(EKF),Polar(UKF)};
    int scenario,trial,k,t,ok,last=-1,previous_t=0;
    double v,z;
    std::string line;
    while(std::getline(std::cin,line)) {
        std::istringstream input(line);
        std::string extra;
        if(!(input>>scenario>>trial>>k>>t>>v>>ok>>z) || (input>>extra)
           || trial<1 || scenario<0 || scenario>2 || k<1 || k>180
           || (ok!=0 && ok!=1) || !(v>0) || !std::isfinite(z)) return 2;
        const int group=3*(trial-1)+scenario;
        if(group*180+k!=last+2 || t!=k-1+15*((k-1)/15)) return 2;
        ++last;
        if(k==1) {
            f={Polar(KF),Polar(EKF),Polar(UKF)};
            previous_t=0;
        }
        std::cout << scenario << ' ' << trial << ' ' << k;
        for(auto& p:f) {
            p.sample(t-previous_t,v,ok,z);
            for(int i=0;i<3;++i) std::cout << ' ' << p.x[i];
            for(int i=0;i<3;++i) for(int j=0;j<=i;++j) std::cout << ' ' << p.P(i,j);
            std::cout << ' ' << p.nis;
        }
        std::cout << '\n';
        previous_t=t;
    }
    return last>=0 && (last+1)%540==0 ? 0:2;
}
